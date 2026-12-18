"""Current wars (Wars > Current wars): one profile per war typed into the contract's conflicts.yaml
(what it is, the sides and who backs them), with every figure worked out from the app's own data:

* deaths and events: located events (table conflict_events: UCDP and ACLED) in the war's countries,
  inside its box when it has one, from the day it began;
* which way it is heading: the last four weeks of events and deaths against the four before, from
  the newest day either source has for those countries, beside CrisisWatch's latest rating;
* displaced: UNHCR's internally displaced people and refugees from the war's countries (all causes).

Functions take `rows` (main.rows) so they can be tested on a small database, and answer empty
parts on a warehouse without these tables."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Callable

from worldmodel_contract import osint

Rows = Callable[..., list[dict]]

UCDP = ("ucdp_ged", "ucdp_candidate")
WINDOW = 28  # days in each half of the "which way it is heading" comparison
CW_WORDS = {"deteriorated": "worse", "risk_alert": "risk alert", "unchanged": "unchanged", "improved": "better",
            "resolution_opportunity": "chance of a settlement"}


def _safe(rows: Rows, sql: str, params: list | None = None) -> list[dict]:
    try:
        return rows(sql, params or [])
    except Exception:  # noqa: BLE001 - warehouses without the OSINT tables
        return []


def _iso(d) -> str | None:
    return d.isoformat() if hasattr(d, "isoformat") else (str(d) if d else None)


def _where(c: dict) -> tuple[str, list]:
    """SQL (and its parameters) picking the war's events: its countries, its box, the kinds counted as violence."""
    sql = "entity_id IN (SELECT unnest(?)) AND kind IN (SELECT unnest(?))"
    params: list = [list(c["countries"]), sorted(osint.VIOLENCE)]
    a = c.get("area")
    if a:
        sql += " AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?"
        params += [a["south"], a["north"], a["west"], a["east"]]
    return sql, params


def _began(c: dict) -> date:
    b = c.get("began")
    return b if isinstance(b, date) else date.fromisoformat(str(b))


def heading(rows: Rows, c: dict) -> dict:
    """Which way the war is heading: events and deaths in the last four weeks against the four before (from
    the newest day the sources have for it), and the same a month earlier for the mark beside it."""
    where, params = _where(c)
    last = _safe(rows, f"SELECT max(day) AS d FROM conflict_events WHERE {where}", params)
    end = last[0]["d"] if last and last[0]["d"] else None
    if end is None:
        return {"word": None, "why": "No located events held for it yet."}
    # ACLED, when it covers the war lately, else UCDP: mixing them would count some events twice.
    src = _safe(rows, f"""SELECT source_id, count(*) AS n FROM conflict_events WHERE {where} AND day > ?
        GROUP BY 1 ORDER BY 2 DESC""", [*params, end - timedelta(days=90)])
    use = "acled" if any(r["source_id"] == "acled" for r in src) else "ucdp"
    srcs = ["acled"] if use == "acled" else list(UCDP)

    def window(stop: date) -> tuple[dict, dict]:
        got = _safe(rows, f"""SELECT day > ? AS recent, count(*) AS events, coalesce(sum(deaths), 0) AS deaths
            FROM conflict_events WHERE {where} AND source_id IN (SELECT unnest(?)) AND day > ? AND day <= ? GROUP BY 1""",
                    [stop - timedelta(days=WINDOW), *params, srcs, stop - timedelta(days=2 * WINDOW), stop])
        now = next((r for r in got if r["recent"]), {"events": 0, "deaths": 0})
        before = next((r for r in got if not r["recent"]), {"events": 0, "deaths": 0})
        return now, before

    def word(now: dict, before: dict) -> tuple[str, float]:
        change = []
        for k, floor in (("deaths", 10), ("events", 5)):
            a, b = float(now[k] or 0), float(before[k] or 0)
            if a + b >= floor:
                change.append(max(-1.0, min(1.0, (a - b) / max(b, 1.0))))
        score = sum(change) / len(change) if change else 0.0
        return ("escalating" if score >= 0.2 else "calming" if score <= -0.2 else "about the same"), score

    now, before = window(end)
    w, score = word(now, before)
    prev_w, _ = word(*window(end - timedelta(days=WINDOW)))
    cw = _safe(rows, """SELECT entity_id, subkind, start_date FROM events WHERE kind = 'crisiswatch' AND entity_id IN (SELECT unnest(?))
        QUALIFY row_number() OVER (PARTITION BY entity_id ORDER BY start_date DESC) = 1""", [list(c["countries"])])
    return {"word": w, "score": round(score, 2), "before": prev_w, "to": _iso(end), "source": use,
            "now": {"events": int(now["events"] or 0), "deaths": int(now["deaths"] or 0)},
            "prior": {"events": int(before["events"] or 0), "deaths": int(before["deaths"] or 0)},
            "crisiswatch": [{"entity_id": r["entity_id"], "rating": r["subkind"], "word": CW_WORDS.get(r["subkind"], r["subkind"]),
                             "month": _iso(r["start_date"])[:7]} for r in cw]}


def _deaths(rows: Rows, c: dict) -> dict:
    """Deaths recorded since the war began: UCDP (best, low, high, civilians) and ACLED, apart."""
    where, params = _where(c)
    got = _safe(rows, f"""SELECT source_id IN (SELECT unnest(?)) AS ucdp, count(*) AS events, sum(deaths) AS deaths,
        sum(coalesce(deaths_low, deaths)) AS low, sum(coalesce(deaths_high, deaths)) AS high,
        sum(CASE WHEN kind = 'onesided' THEN deaths END) AS civilians, min(day) AS first, max(day) AS last,
        sum(CASE WHEN day > current_date - INTERVAL 365 DAY THEN deaths END) AS last12
        FROM conflict_events WHERE {where} AND day >= ? GROUP BY 1""", [list(UCDP), *params, _began(c)])
    out: dict = {}
    for r in got:
        key = "ucdp" if r["ucdp"] else "acled"
        out[key] = {"deaths": int(r["deaths"] or 0), "events": int(r["events"] or 0), "first": _iso(r["first"]), "last": _iso(r["last"]),
                    "last12": int(r["last12"] or 0)}
        if key == "ucdp":
            out[key] |= {"low": int(r["low"] or 0), "high": int(r["high"] or 0), "civilians": int(r["civilians"] or 0)}
    return out


def _displaced(rows: Rows, ids: list[str]) -> list[dict]:
    got = _safe(rows, """SELECT entity_id, indicator_id, value, year(period_start) AS year FROM series
        WHERE indicator_id IN ('idps', 'refugees_from') AND entity_id IN (SELECT unnest(?)) AND breakdown = '' AND variant = 'central'
        QUALIFY row_number() OVER (PARTITION BY entity_id, indicator_id ORDER BY period_start DESC) = 1""", [ids])
    by: dict[str, dict] = {}
    for r in got:
        by.setdefault(r["entity_id"], {"entity_id": r["entity_id"]})[r["indicator_id"]] = {"value": r["value"], "year": r["year"]}
    return [by[i] for i in ids if i in by]


def _names(rows: Rows, ids: set[str]) -> dict[str, str]:
    got = _safe(rows, "SELECT entity_id, coalesce(short_name, name) AS n FROM entities WHERE entity_id IN (SELECT unnest(?))", [sorted(ids)])
    return {r["entity_id"]: r["n"] for r in got}


def _who(c: dict) -> set[str]:
    ids = set(c["countries"])
    for s in c["sides"]:
        if s.get("entity"):
            ids.add(s["entity"])
        ids |= {b["who"] for b in s.get("backers") or []}
    ids |= {o["who"] for o in c.get("others") or []}
    return ids


def _sides(c: dict, names: dict[str, str]) -> list[dict]:
    out = []
    for s in c["sides"]:
        out.append({"name": s["name"], "entity": s.get("entity"),
                    "backers": [{"who": b["who"], "name": names.get(b["who"], b["who"]), "entity": b["who"] if b["who"] in names else None,
                                 "how": [osint.BACKING.get(h, h) for h in b.get("how") or []], "alleged": bool(b.get("alleged")),
                                 "note": b.get("note")} for b in s.get("backers") or []]})
    return out


def _summary(rows: Rows, c: dict, names: dict[str, str], today: date) -> dict:
    began = _began(c)
    kinds = osint.conflicts_file().get("kinds") or {}
    return {"id": c["id"], "name": c["name"], "kind": c["kind"], "kind_label": kinds.get(c["kind"], c["kind"]), "region": c.get("region"),
            "began": _iso(began), "days": (today - began).days, "countries": list(c["countries"]),
            "country_names": [names.get(e, e) for e in c["countries"]], "note": c.get("note"), "area": c.get("area"),
            "sides": [{"name": s["name"], "entity": s.get("entity"), "backers": len(s.get("backers") or [])} for s in c["sides"]],
            "tracker": c.get("tracker")}


def listing(rows: Rows, today: date | None = None) -> dict:
    """Every current war with its days running, deaths recorded since it began and which way it is heading."""
    today = today or date.today()
    cs = osint.conflicts()
    names = _names(rows, set().union(*(_who(c) for c in cs)) if cs else set())
    out = []
    for c in cs:
        out.append({**_summary(rows, c, names, today), "deaths": _deaths(rows, c), "heading": heading(rows, c)})
    return {"conflicts": out, "checked_until": osint.conflicts_file().get("checked_until"),
            "kinds": osint.conflicts_file().get("kinds") or {}}


def detail(rows: Rows, conflict_id: str, today: date | None = None) -> dict | None:
    """One war: what it is, sides and backers, deaths by month (UCDP and ACLED apart), where the fighting is
    (places and located events over the last year), displaced, and which way it is heading."""
    c = osint.conflict(conflict_id)
    if c is None:
        return None
    today = today or date.today()
    names = _names(rows, _who(c))
    where, params = _where(c)
    since = max(_began(c), today - timedelta(days=3 * 365))
    monthly = _safe(rows, f"""SELECT strftime(day, '%Y-%m') AS m, source_id IN (SELECT unnest(?)) AS ucdp, sum(deaths) AS deaths,
        count(*) AS events FROM conflict_events WHERE {where} AND day >= ? GROUP BY 1, 2 ORDER BY 1""", [list(UCDP), *params, since])
    months: dict[str, dict] = {}
    for r in monthly:
        m = months.setdefault(r["m"], {"month": r["m"], "ucdp": None, "acled": None, "ucdp_events": 0, "acled_events": 0})
        k = "ucdp" if r["ucdp"] else "acled"
        m[k] = int(r["deaths"] or 0)
        m[f"{k}_events"] = int(r["events"] or 0)
    year_ago = today - timedelta(days=365)
    places = _safe(rows, f"""SELECT coalesce(admin1, place, entity_id) AS place, entity_id, count(*) AS events, sum(deaths) AS deaths
        FROM conflict_events WHERE {where} AND day > ? GROUP BY 1, 2 ORDER BY deaths DESC NULLS LAST, events DESC LIMIT 10""",
                    [*params, year_ago])
    dots = _safe(rows, f"""SELECT lat, lon, sum(deaths) AS deaths, count(*) AS events, any_value(coalesce(place, admin1)) AS place
        FROM conflict_events WHERE {where} AND day > ? AND lat IS NOT NULL GROUP BY round(lat, 1), round(lon, 1), lat, lon
        ORDER BY deaths DESC NULLS LAST LIMIT 1500""", [*params, year_ago])
    tracker = c.get("tracker")
    return {**_summary(rows, c, names, today), "sides": _sides(c, names),
            "others": [{"who": o["who"], "name": names.get(o["who"], o["who"]), "role": o.get("role")} for o in c.get("others") or []],
            "links": list(c.get("links") or []), "deaths": _deaths(rows, c), "heading": heading(rows, c),
            "months": [months[k] for k in sorted(months)], "places": [{**p, "deaths": int(p["deaths"] or 0)} for p in places],
            "dots": [{"lat": d["lat"], "lon": d["lon"], "deaths": int(d["deaths"] or 0), "events": int(d["events"]), "place": d["place"]}
                     for d in dots],
            "displaced": [{**d, "name": names.get(d["entity_id"], d["entity_id"])} for d in _displaced(rows, list(c["countries"]))],
            "tracker": tracker if tracker and osint.war(tracker) else None,
            "checked_until": osint.conflicts_file().get("checked_until")}


def of_country(rows: Rows, entity: str) -> list[dict]:
    """The current wars a country fights in, backs a side of, or has fighting in: for its page and the map's ties."""
    out = []
    for c in osint.conflicts():
        role = None
        if entity in c["countries"]:
            role = "fighting on its land"
        for i, s in enumerate(c["sides"]):
            if s.get("entity") == entity:
                role = "one side"
            for b in s.get("backers") or []:
                if b["who"] == entity and not role:
                    how = ", ".join(osint.BACKING.get(h, h) for h in b.get("how") or [])
                    role = f"backs {s['name']}{f' ({how})' if how else ''}{' (alleged)' if b.get('alleged') else ''}"
        if role:
            out.append({"id": c["id"], "name": c["name"], "role": role})
    return out
