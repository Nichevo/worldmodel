"""What slows each port down, and port labour agreements coming up (Port pressure > Causes and
Strike watch). Reads port_cause_weeks, port_strikes, port_weather, traffic_impacts and
conflict_events (absent before schema 1.19.0: every function then answers empty) and the
typed-in agreements in port_labour.yaml.

The strike chance is a rule of thumb, said as such on the page: 15% to start; more if the last
round ended in a strike, if bargaining, a strike ballot or a strike notice is under way, if the
agreement has run out, or if port workers struck or protested at its ports in the last 90 days;
halved when the end is over two years off. Shown as low (under 20%), medium (under 40%) or high."""

from __future__ import annotations

import re
import statistics
from collections import defaultdict
from datetime import date, timedelta
from typing import Callable

from worldmodel_contract import catalogue

from worldmodel_api.ports import _has, _layer_props, _r

Q = Callable[[str, list], list[dict]]

CAUSES = ("strike", "storm", "weather", "holiday", "none")
CAUSE_NAMES = {"strike": "Strike or lockout", "storm": "Storm, quake or flood", "weather": "Gales, big swell or heavy rain",
               "holiday": "Public holidays", "none": "Not explained"}
DAY_KINDS = (("strike", "strike_days", "Strike or lockout"), ("storm", "storm_days", "Storm, quake or flood (PortWatch)"),
             ("wind", "wind_days", "Gusts of 60 km/h or more"), ("swell", "swell_days", "Waves of 4 m or more"),
             ("rain", "rain_days", "Rain of 50 mm or more"), ("holiday", "holiday_days", "Public holiday"))
PORT_WORDS = re.compile(r"\b(port of|port|harbour|harbor|seaport|seaports|terminal|terminals)\b")
WORKER_LIKE = ("%port worker%", "%dock%", "%wharf%", "%stevedor%", "%longshore%", "%maritime union%", "%seafarer%")
STATUS_NAMES = {"settled": "Agreement in place", "bargaining": "Bargaining under way", "ballot": "Strike ballot or protected action approved",
                "notice": "Strike notice given", "expired": "Ran out without a new agreement"}


def name_key(name: str) -> str:
    """A port name cut to what usually matches between sources (as data/network_tables.port_name_key)."""
    s = str(name or "").lower()
    s = re.sub(r"\(.*?\)", " ", s).split(",")[0]
    s = PORT_WORDS.sub(" ", s)
    return re.sub(r"[^a-z]+", "", s)


def match_ports(names: list[str], country: str, ports: dict[str, dict]) -> dict[str, str]:
    """name -> PortWatch port id within the country (same key, else one port whose key starts with it)."""
    cands = [(name_key(p.get("name") or ""), pid) for pid, p in ports.items() if p.get("country") == country]
    out = {}
    for n in names:
        k = name_key(n)
        same = [pid for ck, pid in cands if ck == k]
        near = {pid for ck, pid in cands if len(ck) >= 5 and len(k) >= 5 and (ck.startswith(k) or k.startswith(ck))}
        if same:
            out[n] = same[0]
        elif len(near) == 1:
            out[n] = near.pop()
    return out


def causes(q: Q, ids: list[str] | None = None, entity: str | None = None, years: int = 3, n: int = 12) -> dict:
    """Calls lost against normal by cause for each port over the last `years` years, as a share of
    its normal calls: the ports asked for, else the busiest with weather kept or a strike, else the busiest."""
    if not _has(q, "port_cause_weeks"):
        return {"ports": [], "years": years, "weather_ports": 0}
    last = q("SELECT max(week) AS w FROM port_cause_weeks", [])[0]["w"]
    if not last:
        return {"ports": [], "years": years, "weather_ports": 0}
    since = last - timedelta(days=364 * years)
    weather_ports = {r["port_id"] for r in q("SELECT DISTINCT port_id FROM port_weather", [])} if _has(q, "port_weather") else set()
    struck = {r["port_id"] for r in q("SELECT DISTINCT port_id FROM port_strikes", [])} if _has(q, "port_strikes") else set()
    where, params = ["week >= ?", "normal IS NOT NULL"], [since]
    if ids:
        where.append(f"port_id IN ({', '.join('?' * len(ids))})")
        params += ids
    if entity:
        where.append("entity_id = ?")
        params.append(entity)
    got = q(f"""SELECT port_id, any_value(entity_id) AS entity_id, sum(normal) AS normal, sum(value) AS value, sum(lost) AS lost,
                       {', '.join(f"sum(lost) FILTER (WHERE cause = '{c}') AS {c}" for c in CAUSES)},
                       {', '.join(f'sum({col}) AS d_{k}' for k, col, _ in DAY_KINDS)}
                FROM port_cause_weeks WHERE {' AND '.join(where)} GROUP BY 1""", params)
    if not ids:
        known = [g for g in got if g["port_id"] in weather_ports or g["port_id"] in struck]
        got = sorted(known or got, key=lambda g: -(g["normal"] or 0))[:n]
    props = _layer_props(q, "ports")
    out = []
    for g in got:
        norm = g["normal"] or 0
        if norm <= 0:
            continue
        p = props.get(g["port_id"], {})
        out.append({"id": g["port_id"], "name": p.get("name") or g["port_id"], "entity_id": g["entity_id"] or p.get("country"),
                    "normal": round(norm), "lost": round(g["lost"] or 0), "lost_pct": _r(100 * (g["lost"] or 0) / norm, 2),
                    "by": {c: _r(100 * (g[c] or 0) / norm, 2) for c in CAUSES},
                    "days": {k: int(g[f"d_{k}"] or 0) for k, _, _ in DAY_KINDS}, "weather": g["port_id"] in weather_ports})
    out.sort(key=lambda r: -(r["normal"]))
    return {"ports": out, "years": years, "since": since.isoformat(), "weather_ports": len(weather_ports),
            "names": CAUSE_NAMES}


def costs(q: Q, years: int = 6) -> dict:
    """What a day of each cause usually costs: in weeks where only that cause applied, the share of
    normal calls lost for each day of it (median, capped at a whole day), how many such weeks, and
    for strikes and storms the median days to get back (traffic_impacts). Ordinary weeks (no cause)
    give the noise to compare with."""
    if not _has(q, "port_cause_weeks"):
        return {"rows": [], "ordinary_pct": None}
    last = q("SELECT max(week) AS w FROM port_cause_weeks", [])[0]["w"]
    if not last:
        return {"rows": [], "ordinary_pct": None}
    since = last - timedelta(days=364 * years)
    cols = [col for _, col, _ in DAY_KINDS]
    got = q(f"""SELECT {', '.join(cols)}, lost, normal FROM port_cause_weeks
                WHERE week >= ? AND normal >= 20 AND ({' + '.join(cols)}) > 0""", [since])
    per: dict[str, list[float]] = defaultdict(list)
    for g in got:
        on = [k for k, col, _ in DAY_KINDS if g[col]]
        if len(on) != 1:
            continue
        k = on[0]
        days = g[dict((a, b) for a, b, _ in DAY_KINDS)[k]]
        per[k].append(min(1.0, (g["lost"] or 0) / g["normal"] * 7 / days))
    ordinary = q("""SELECT avg(lost / normal) AS m FROM port_cause_weeks WHERE week >= ? AND normal >= 20 AND cause = 'none'""",
                 [since])[0]["m"]
    rec: dict[str, list[int]] = defaultdict(list)
    worst: dict[str, list[float]] = defaultdict(list)
    if _has(q, "traffic_impacts"):
        for r in q("""SELECT origin, hazard, recover_days, worst_pct FROM traffic_impacts
                      WHERE place_kind = 'port' AND clear AND start_date >= ?""", [since]):
            k = "strike" if r["hazard"] == "strike" else "storm" if r["origin"] == "portwatch" else None
            if k:
                worst[k].append(r["worst_pct"])
                if r["recover_days"] is not None:
                    rec[k].append(r["recover_days"])
    rows = []
    for k, _, name in DAY_KINDS:
        vals = per.get(k) or []
        rows.append({"cause": k, "name": name, "weeks": len(vals), "per_day_pct": _r(100 * statistics.median(vals), 1) if vals else None,
                     "recover_days": statistics.median(rec[k]) if rec.get(k) else None,
                     "worst_pct": _r(statistics.median(worst[k])) if worst.get(k) else None, "events": len(worst.get(k) or [])})
    return {"rows": rows, "ordinary_pct": _r(100 * ordinary, 1) if ordinary is not None else None, "years": years}


def cause_weeks(q: Q, port_id: str, start: int = 2019) -> list[dict]:
    """One port's weeks with something going on, for bands on its weekly chart."""
    if not _has(q, "port_cause_weeks"):
        return []
    got = q(f"""SELECT week, cause, {', '.join(col for _, col, _ in DAY_KINDS)} FROM port_cause_weeks
                WHERE port_id = ? AND cause <> 'none' AND year(week) >= ? ORDER BY week""", [port_id, start])
    return [{"week": g["week"].isoformat(), "cause": g["cause"], **{k: g[col] for k, col, _ in DAY_KINDS if g[col]}} for g in got]


def past_strikes(q: Q) -> list[dict]:
    """Every port strike kept, newest first, each with its ports and what it did (traffic_impacts)."""
    if not _has(q, "port_strikes"):
        return []
    got = q("""SELECT s.strike_id, any_value(s.origin) AS origin, any_value(s.title) AS title, any_value(s.kind) AS kind,
                      min(s.start_date) AS start_date, max(s.end_date) AS end_date, bool_or(s.approx) AS approx, any_value(s.ref) AS ref,
                      list(DISTINCT s.port_name) AS ports, any_value(s.entity_id) AS entity_id,
                      sum(i.lost_calls) AS lost_calls, min(i.worst_pct) AS worst_pct, max(i.recover_days) AS recover_days
               FROM port_strikes s LEFT JOIN traffic_impacts i ON i.event_key = 'strike:' || s.strike_id AND i.place_id = s.port_id
               GROUP BY s.strike_id ORDER BY start_date DESC""", []) if _has(q, "traffic_impacts") else []
    return [{**g, "start_date": g["start_date"].isoformat(), "end_date": g["end_date"].isoformat(),
             "lost_calls": _r(g["lost_calls"], 0), "worst_pct": _r(g["worst_pct"]), "ports": sorted(p for p in g["ports"] if p)}
            for g in got]


def chance(a: dict, signals: dict, today: date) -> tuple[float, list[str]]:
    """The rule of thumb (see the module text) and the reasons that moved it."""
    p, why = 0.15, ["15% to start: about one round in six or seven ends in a strike"]
    past = a.get("past") or []
    if past and past[-1].get("strike"):
        p += 0.15
        why.append("+15%: the last round ended in a strike")
    st = a.get("status") or "settled"
    if st == "bargaining":
        p += 0.10
        why.append("+10%: bargaining under way")
    elif st == "ballot":
        p += 0.20
        why.append("+20%: strike ballot or protected action approved")
    elif st == "notice":
        p += 0.35
        why.append("+35%: strike notice given")
    end = date.fromisoformat(a["end"]) if a.get("end") else None
    if end and end < today and st not in ("settled",):
        p += 0.05
        why.append("+5%: the agreement has run out")
    if signals.get("recent_strikes"):
        p += 0.15
        why.append("+15%: port workers struck at these ports in the last 90 days")
    elif signals.get("protests"):
        p += 0.10
        why.append(f"+10%: {signals['protests']} port workers' protest{'s' if signals['protests'] > 1 else ''} near these ports in the last 90 days")
    if end and (end - today).days > 730:
        p *= 0.5
        why.append("halved: the end is more than two years off")
    return round(min(p, 0.85), 2), why


def level(p: float) -> str:
    return "low" if p < 0.2 else "medium" if p < 0.4 else "high"


def strike_watch(q: Q, today: date | None = None) -> dict:
    """Port labour agreements soonest-ending first, with their ports, signs so far and the strike chance."""
    today = today or date.today()
    data = catalogue.port_labour()
    props = _layer_props(q, "ports")
    recent_strikes: dict[str, int] = defaultdict(int)
    if _has(q, "port_strikes"):
        for r in q("SELECT port_id, count(*) AS n FROM port_strikes WHERE end_date >= ? GROUP BY 1", [today - timedelta(days=90)]):
            recent_strikes[r["port_id"]] = r["n"]
    have_events = _has(q, "conflict_events")
    rows, n_past, n_struck = [], 0, 0
    for a in data["agreements"]:
        found = match_ports(a["ports"], a["country"], props)
        ids = sorted(set(found.values()))
        protests = 0
        if have_events and ids:
            boxes = " OR ".join("(lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?)" for _ in ids)
            params: list = [today - timedelta(days=90)]
            for pid in ids:
                p = props.get(pid, {})
                if p.get("lat") is None:
                    params += [0, -1, 0, -1]
                    continue
                params += [p["lat"] - 0.2, p["lat"] + 0.2, p["lon"] - 0.25, p["lon"] + 0.25]
            like = " OR ".join("lower(coalesce(note, '') || ' ' || coalesce(actors, '')) LIKE ?" for _ in WORKER_LIKE)
            protests = q(f"""SELECT count(*) AS n FROM conflict_events WHERE day >= ? AND kind IN ('protest', 'riot')
                             AND ({boxes}) AND ({like})""", [*params, *WORKER_LIKE])[0]["n"]
        signals = {"recent_strikes": sum(recent_strikes.get(pid, 0) for pid in ids), "protests": protests}
        p, why = chance(a, signals, today)
        n_past += len(a["past"])
        n_struck += sum(1 for x in a["past"] if x["strike"])
        end = date.fromisoformat(a["end"]) if a["end"] else None
        rows.append({"id": a["id"], "name": a["name"], "employer": a.get("employer"), "union": a.get("union"),
                     "country": a["country"], "ports": a["ports"], "port_ids": ids, "missing_ports": [n for n in a["ports"] if n not in found],
                     "end": a["end"], "days_to_end": (end - today).days if end else None, "status": a["status"],
                     "status_name": STATUS_NAMES.get(a["status"], a["status"]), "past": a["past"], "ref": a.get("ref"),
                     "search": a.get("search"), "signals": signals, "chance": p, "level": level(p), "why": why})
    rows.sort(key=lambda r: (r["end"] is None, r["end"] or ""))
    return {"agreements": rows, "past_rounds": n_past, "past_struck": n_struck, "today": today.isoformat(),
            "strikes": past_strikes(q)}


def strike_happened(q: Q, agreement_id: str, start: str, end: str) -> bool | None:
    """Whether a strike or lockout was kept at the agreement's ports between start and end
    (for settling a logged strike call). None when the agreement or the tables are unknown."""
    a = next((x for x in catalogue.port_labour()["agreements"] if x["id"] == agreement_id), None)
    if not a or not _has(q, "port_strikes"):
        return None
    ids = sorted(set(match_ports(a["ports"], a["country"], _layer_props(q, "ports")).values()))
    if not ids:
        return None
    got = q(f"""SELECT count(*) AS n FROM port_strikes WHERE port_id IN ({', '.join('?' * len(ids))})
                AND start_date <= ? AND end_date >= ?""", [*ids, end, start])
    return bool(got[0]["n"])


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    import math
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(min(1.0, a)))


def nearest_port(q: Q, lat: float | None, lon: float | None, within_km: float = 25) -> dict | None:
    """The PortWatch port nearest a place, within `within_km`."""
    if lat is None or lon is None:
        return None
    best = None
    for pid, p in _layer_props(q, "ports").items():
        if p.get("lat") is None:
            continue
        d = _km(lat, lon, p["lat"], p["lon"])
        if d <= within_km and (best is None or d < best[0]):
            best = (d, {"id": pid, "name": p.get("name"), "country": p.get("country"), "km": round(d, 1)})
    return best[1] if best else None


def ship_days(q: Q, lat: float | None, lon: float | None, calls: list[dict], late_h: float = 2) -> dict | None:
    """The ships we followed at a port on gale or big-swell days, on strike days and on calm days:
    calls, share arriving late and median time in port. The day is the arrival's, in UTC. None when
    the port has no PortWatch match or no weather kept."""
    from datetime import datetime, timezone

    pw = nearest_port(q, lat, lon)
    if not pw or not _has(q, "port_weather"):
        return None
    days = [datetime.fromtimestamp(c["arr_at"], timezone.utc).date() for c in calls if c.get("arr_at")]
    if not days:
        return {"port": pw, "groups": [], "weather_days": 0}
    lo, hi = min(days), max(days)
    rough = {r["day"]: r for r in q("""SELECT day, gust_kmh, wave_m FROM port_weather WHERE port_id = ? AND day BETWEEN ? AND ?""",
                                     [pw["id"], lo, hi])}
    struck: set = set()
    if _has(q, "port_strikes"):
        for r in q("SELECT start_date, end_date FROM port_strikes WHERE port_id = ? AND end_date >= ? AND start_date <= ?", [pw["id"], lo, hi]):
            d = r["start_date"]
            while d <= r["end_date"]:
                struck.add(d)
                d += timedelta(days=1)
    groups: dict[str, list[dict]] = {"strike": [], "gale": [], "calm": []}
    for c in calls:
        if not c.get("arr_at"):
            continue
        d = datetime.fromtimestamp(c["arr_at"], timezone.utc).date()
        w = rough.get(d)
        if d in struck:
            groups["strike"].append(c)
        elif w and ((w["gust_kmh"] or 0) >= 60 or (w["wave_m"] or 0) >= 4):
            groups["gale"].append(c)
        elif w:
            groups["calm"].append(c)
    names = {"strike": "Strike or lockout days", "gale": "Gusts of 60 km/h or waves of 4 m", "calm": "Calmer days"}
    out = []
    for k, cs in groups.items():
        timed = [c for c in cs if c.get("arr_late_h") is not None]
        stays = [c["stay_h"] for c in cs if c.get("stay_h") is not None and c["stay_h"] >= 0]
        out.append({"kind": k, "name": names[k], "calls": len(cs),
                    "late_pct": _r(100 * sum(1 for c in timed if c["arr_late_h"] > late_h) / len(timed)) if timed else None,
                    "stay_median_h": _r(statistics.median(stays)) if stays else None})
    return {"port": pw, "groups": out, "weather_days": len(rough)}
