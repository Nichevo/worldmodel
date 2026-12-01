"""What was going on at each port in the weeks it fell short of normal: strikes, storms, wind,
swell, rain and holidays.

Made by the build after port pressure (traffic_weekly, traffic_impacts) and the OSINT tables
(conflict_events):

* port_strikes: port strikes and lockouts, one row per port reached: the typed-in list
  (worldmodel_contract port_labour.yaml, ports matched to IMF PortWatch by name within the
  country), and, unless Settings › port_strikes_acled is off, strikes by dock and port workers in
  ACLED within 20 km of a port, days a week or less apart joined into one. A typed-in strike wins
  where both cover the same port and days.
* traffic_impacts gains one row per strike and port (origin strikes, hazard strike), measured
  exactly as storms are, so Port pressure's patterns show what usually happens after a strike.
* port_cause_weeks: each port's week with the days it held of strike, storm (PortWatch's
  disruptions, droughts left out, at most three weeks each), gusts of 60 km/h or more, waves of
  4 m or more, rain of 50 mm or more (port_weather) and national public holidays (events), the
  calls short of normal, and the first cause that applies (strike, storm, weather, holiday).

All of it describes what coincided, not proof of cause.
"""

from __future__ import annotations

import json
import logging
import math
import re
from datetime import date, timedelta

import duckdb
import numpy as np

from worldmodel_data import port_pressure
from worldmodel_data.network_tables import match_port, port_name_key

log = logging.getLogger(__name__)

STRIKES_DDL = """CREATE TABLE port_strikes (strike_id VARCHAR, origin VARCHAR, port_id VARCHAR, port_name VARCHAR,
    entity_id VARCHAR, start_date DATE, end_date DATE, kind VARCHAR, title VARCHAR, approx BOOLEAN, ref VARCHAR)"""
WEEKS_DDL = """CREATE TABLE port_cause_weeks (port_id VARCHAR, entity_id VARCHAR, week DATE, value DOUBLE, normal DOUBLE,
    lost DOUBLE, strike_days INTEGER, storm_days INTEGER, wind_days INTEGER, swell_days INTEGER, rain_days INTEGER,
    holiday_days INTEGER, cause VARCHAR)"""

GUST_KMH = 60.0
WAVE_M = 4.0
RAIN_MM = 50.0
STORM_MAX_DAYS = 21
NEAR_KM = 20.0
JOIN_DAYS = 7
# Who: dock and port workers by any of their names; what: a stoppage, not only a march
WORKERS = re.compile(r"\b(dock ?workers?|dockers?|wharfies|waterside workers?|stevedor\w*|longshore\w*|port workers?|"
                     r"port employees|port staff|harbou?r workers?|maritime union|ilwu|crane operators?|lashers?)\b", re.I)
STOPPAGE = re.compile(r"\b(strike|strikes|striking|walk-?outs?|walk(?:ed|s|ing)? (?:out|off)|stoppages?|lock-?outs?|locked out|industrial action|work-to-rule)\b", re.I)


def _has(con, table: str) -> bool:
    return port_pressure._has(con, table)


def _settings() -> dict:
    try:
        from worldmodel_contract.local import load_settings
        from worldmodel_data.config import paths
        return load_settings(paths().home)
    except Exception:  # noqa: BLE001 - settings unreadable: defaults
        return {}


def _ports(con) -> list[dict]:
    """IMF PortWatch ports from the ports layer: id, name, country (ISO3), lat, lon."""
    try:
        row = con.execute("SELECT geojson FROM layers WHERE layer_id = 'ports'").fetchone()
    except duckdb.Error:
        return []
    out = []
    for f in json.loads(row[0]).get("features") or [] if row and row[0] else []:
        p, c = f.get("properties") or {}, (f.get("geometry") or {}).get("coordinates") or [None, None]
        if p.get("id") and c[0] is not None:
            out.append({"id": p["id"], "name": p.get("name"), "country": p.get("country"), "lon": c[0], "lat": c[1]})
    return out


def list_strikes(ports: list[dict], strikes: list[dict]) -> tuple[list[dict], list[str]]:
    """The typed-in strikes, one per port matched: dicts with the port_strikes columns (entity
    left empty), and the names that matched no port."""
    by_country: dict[str, list[tuple[str, str]]] = {}
    names = {}
    for p in ports:
        by_country.setdefault(p["country"] or "", []).append((port_name_key(p["name"] or ""), p["id"]))
        names[p["id"]] = p["name"]
    out, missed = [], []
    for s in strikes:
        for name in s["ports"]:
            pid = match_port(name, by_country.get(s["country"], []))
            if not pid:
                missed.append(f"{name} ({s['country']})")
                continue
            out.append({"strike_id": s["id"], "origin": "list", "port_id": pid, "port_name": names.get(pid) or name,
                        "start_date": date.fromisoformat(s["start"]), "end_date": date.fromisoformat(s["end"]),
                        "kind": s["kind"], "title": s["title"], "approx": s["approx"], "ref": s.get("ref")})
    return out, missed


def _km(lat1, lon1, lat2, lon2):
    """Great-circle km from one point to arrays of points."""
    r = math.pi / 180
    a = np.sin((lat2 - lat1) * r / 2) ** 2 + np.cos(lat1 * r) * np.cos(lat2 * r) * np.sin((lon2 - lon1) * r / 2) ** 2
    return 6371 * 2 * np.arcsin(np.sqrt(np.clip(a, 0, 1)))


def acled_strikes(ports: list[dict], events: list[tuple]) -> list[dict]:
    """Port strikes in ACLED: events (day, lat, lon, note, actors, place) whose words name dock or
    port workers and a stoppage, within 20 km of a port; days a week or less apart at the same
    port joined into one strike."""
    if not ports:
        return []
    lat = np.array([p["lat"] for p in ports], dtype=float)
    lon = np.array([p["lon"] for p in ports], dtype=float)
    days: dict[str, list[tuple[date, str]]] = {}
    for day, elat, elon, note, actors, place in events:
        text = f"{note or ''} {actors or ''}"
        if elat is None or elon is None or not WORKERS.search(text) or not STOPPAGE.search(text):
            continue
        d = _km(float(elat), float(elon), lat, lon)
        i = int(np.argmin(d))
        if d[i] <= NEAR_KM:
            days.setdefault(ports[i]["id"], []).append((day, (note or place or "Port workers' strike")[:160]))
    names = {p["id"]: p["name"] for p in ports}
    out = []
    for pid, got in days.items():
        got.sort()
        runs: list[list] = []
        for day, note in got:
            if runs and (day - runs[-1][1]).days <= JOIN_DAYS:
                runs[-1][1] = max(runs[-1][1], day)
            else:
                runs.append([day, day, note])
        for a, b, note in runs:
            out.append({"strike_id": f"acled:{pid}:{a.isoformat()}", "origin": "acled", "port_id": pid,
                        "port_name": names.get(pid), "start_date": a, "end_date": b, "kind": "strike",
                        "title": f"Port workers' strike at {names.get(pid) or pid} (ACLED)", "approx": False, "ref": note})
    return out


def _overlaps(a: dict, b: dict) -> bool:
    return a["port_id"] == b["port_id"] and a["start_date"] <= b["end_date"] and b["start_date"] <= a["end_date"]


def _strike_impacts(con, strikes: list[dict]) -> list[tuple]:
    """traffic_impacts rows for each strike at a port with a weekly series (as port_pressure measures events)."""
    pids = sorted({s["port_id"] for s in strikes})
    if not pids or not _has(con, "traffic_weekly"):
        return []
    rows = con.execute("SELECT place_id, week, value, tonnes FROM traffic_weekly WHERE place_kind = 'port' AND place_id IN "
                       f"({', '.join('?' * len(pids))}) ORDER BY place_id, week", pids).fetchall()
    series: dict[str, dict] = {}
    for pid, w, v, t in rows:
        s = series.setdefault(pid, {"weeks": [], "v": [], "t": []})
        s["weeks"].append(w)
        s["v"].append(v or 0.0)
        s["t"].append(t or 0.0)
    out = []
    for st in strikes:
        s = series.get(st["port_id"])
        if not s:
            continue
        idx = {w: i for i, w in enumerate(s["weeks"])}
        si = idx.get(port_pressure.monday(st["start_date"]))
        if si is None:
            continue
        ei = idx.get(port_pressure.monday(min(st["end_date"], s["weeks"][-1])), si)
        v, t = np.array(s["v"], dtype=float), np.array(s["t"], dtype=float)
        got = port_pressure.impact(v, t if t.sum() else None, si, min(ei, si + 12))
        if not got:
            continue
        rec_days = None if got["rec"] is None else (got["rec"] - si) * 7
        clear = got["base"] >= port_pressure.MIN_WEEKLY and got["worst_pct"] <= port_pressure.CLEAR_FALL
        key = f"strike:{st['strike_id']}"
        out.append((f"{key}|port:{st['port_id']}", key, "strikes", st["title"], "strike", st.get("entity_id"),
                    st["start_date"].isoformat(), st["end_date"].isoformat(), "port", st["port_id"], st["port_name"],
                    round(got["base"], 1), got["worst_pct"], s["weeks"][got["worst_i"]].isoformat(), got["lost"], got["lost_t"],
                    rec_days, got["catchup"], clear, json.dumps(got["curve"], separators=(",", ":"))))
    return out


WEEKS_SQL = f"""
WITH ports AS (SELECT place_id AS port_id, any_value(entity_id) AS entity_id FROM traffic_weekly WHERE place_kind = 'port' GROUP BY 1),
days AS (
    SELECT DISTINCT port_id, unnest(generate_series(start_date, end_date, INTERVAL 1 DAY))::DATE AS day, 'strike' AS c
    FROM port_strikes
    UNION ALL
    SELECT DISTINCT port_id, unnest(generate_series(start_date, least(coalesce(end_date, start_date), start_date + {STORM_MAX_DAYS - 1}),
                                    INTERVAL 1 DAY))::DATE, 'storm'
    FROM port_disruptions WHERE port_id <> '' AND start_date IS NOT NULL AND coalesce(hazard, '') <> 'drought'
    UNION ALL SELECT port_id, day, 'wind' FROM port_weather WHERE gust_kmh >= {GUST_KMH}
    UNION ALL SELECT port_id, day, 'swell' FROM port_weather WHERE wave_m >= {WAVE_M}
    UNION ALL SELECT port_id, day, 'rain' FROM port_weather WHERE rain_mm >= {RAIN_MM}
    UNION ALL
    SELECT DISTINCT p.port_id, h.start_date, 'holiday' FROM hol h JOIN ports p ON p.entity_id = h.entity_id
),
wk AS (
    SELECT port_id, date_trunc('week', day)::DATE AS week,
           count(DISTINCT day) FILTER (WHERE c = 'strike') AS strike_days,
           count(DISTINCT day) FILTER (WHERE c = 'storm') AS storm_days,
           count(DISTINCT day) FILTER (WHERE c = 'wind') AS wind_days,
           count(DISTINCT day) FILTER (WHERE c = 'swell') AS swell_days,
           count(DISTINCT day) FILTER (WHERE c = 'rain') AS rain_days,
           count(DISTINCT day) FILTER (WHERE c = 'holiday') AS holiday_days
    FROM days GROUP BY 1, 2
)
INSERT INTO port_cause_weeks
SELECT t.place_id, t.entity_id, t.week, t.value, t.normal,
       CASE WHEN t.normal IS NULL THEN 0 ELSE greatest(0, t.normal - t.value) END,
       coalesce(w.strike_days, 0), coalesce(w.storm_days, 0), coalesce(w.wind_days, 0), coalesce(w.swell_days, 0),
       coalesce(w.rain_days, 0), coalesce(w.holiday_days, 0),
       CASE WHEN coalesce(w.strike_days, 0) > 0 THEN 'strike' WHEN coalesce(w.storm_days, 0) > 0 THEN 'storm'
            WHEN coalesce(w.wind_days, 0) + coalesce(w.swell_days, 0) + coalesce(w.rain_days, 0) > 0 THEN 'weather'
            WHEN coalesce(w.holiday_days, 0) > 0 THEN 'holiday' ELSE 'none' END
FROM traffic_weekly t LEFT JOIN wk w ON w.port_id = t.place_id AND w.week = t.week
WHERE t.place_kind = 'port'
"""


def compute(con: duckdb.DuckDBPyConnection) -> dict[str, int]:
    """Create port_strikes and port_cause_weeks and add strike rows to traffic_impacts. Row counts."""
    from worldmodel_contract import catalogue

    con.execute(STRIKES_DDL)
    con.execute(WEEKS_DDL)
    ports = _ports(con)
    strikes, missed = list_strikes(ports, catalogue.port_labour()["strikes"])
    if missed:
        log.info("port strikes: no PortWatch port found for %s", ", ".join(sorted(set(missed))))
    if _settings().get("port_strikes_acled", True) and _has(con, "conflict_events"):
        got = con.execute("""SELECT day, lat, lon, note, actors, place FROM conflict_events
                             WHERE source_id LIKE 'acled%' AND kind IN ('protest', 'riot', 'strategic') AND day IS NOT NULL""").fetchall()
        for s in acled_strikes(ports, got):
            if not any(_overlaps(s, x) for x in strikes):
                strikes.append(s)
    ent = {}
    if _has(con, "traffic_weekly"):
        ent = dict(con.execute("SELECT place_id, any_value(entity_id) FROM traffic_weekly WHERE place_kind = 'port' GROUP BY 1").fetchall())
    for s in strikes:
        s["entity_id"] = ent.get(s["port_id"])
    cols = ("strike_id", "origin", "port_id", "port_name", "entity_id", "start_date", "end_date", "kind", "title", "approx", "ref")
    if strikes:
        con.executemany(f"INSERT INTO port_strikes VALUES ({', '.join('?' * len(cols))})", [tuple(s[c] for c in cols) for s in strikes])
    impacts = _strike_impacts(con, strikes) if _has(con, "traffic_impacts") else []
    if impacts:
        con.execute("DELETE FROM traffic_impacts WHERE origin = 'strikes'")
        port_pressure._insert(con, "traffic_impacts", impacts)
    n_weeks = 0
    if _has(con, "traffic_weekly"):
        con.execute("CREATE TEMP TABLE hol AS SELECT entity_id, start_date FROM events WHERE kind = 'holiday' "
                    "AND coalesce(subkind, 'national') = 'national'" if _has(con, "events") else
                    "CREATE TEMP TABLE hol (entity_id VARCHAR, start_date DATE)")
        for t, ddl in (("port_disruptions", "port_id VARCHAR, start_date DATE, end_date DATE, hazard VARCHAR"),
                       ("port_weather", "port_id VARCHAR, day DATE, gust_kmh DOUBLE, rain_mm DOUBLE, wave_m DOUBLE")):
            if not _has(con, t):
                con.execute(f"CREATE TABLE {t} ({ddl})")
        con.execute(WEEKS_SQL)
        con.execute("DROP TABLE hol")
        n_weeks = con.execute("SELECT count(*) FROM port_cause_weeks").fetchone()[0]
    return {"port_strikes": len(strikes), "strike_impacts": len(impacts), "port_cause_weeks": n_weeks}
