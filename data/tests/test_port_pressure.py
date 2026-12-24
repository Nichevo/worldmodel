"""Which events are measured at which ports, and which falls stand out (port_pressure.py)."""

import json
from datetime import date, timedelta

import duckdb
import numpy as np
import pytest

from worldmodel_data import port_pressure as P

WEEKS = [date(2019, 1, 7) + timedelta(days=7 * i) for i in range(52 * 5)]
HIT = 52 * 4  # the week the events below begin
PORTS = {"p1": ("Shanghai", "CHN"), "p2": ("Ningbo", "CHN"), "p3": ("Göteborg", "SWE"), "p4": ("Odessa", "UKR"), "p5": ("Tianjin Xin Gang", "CHN")}


def series(entity, base, fall=0.0, wobble=0.0):
    """Five years of weeks at a steady `base`, up and down by `wobble`, with one week down by `fall`."""
    v = np.array([base * (1 + wobble * (1 if i % 2 else -1)) for i in range(len(WEEKS))])
    v[HIT] = base * (1 - fall)
    return {"entity": entity, "weeks": WEEKS, "v": v, "t": None}


@pytest.fixture()
def con():
    con = duckdb.connect()
    con.execute(P.WEEKLY_DDL)
    con.execute(P.IMPACTS_DDL)
    con.execute("CREATE TABLE layers (layer_id VARCHAR, geojson VARCHAR)")
    for layer, names in (("ports", {k: n for k, (n, _) in PORTS.items()}), ("chokepoints", {"c1": "Suez Canal", "c2": "Taiwan Strait"})):
        con.execute("INSERT INTO layers VALUES (?, ?)", [layer, json.dumps({"features": [{"properties": {"id": k, "name": n}} for k, n in names.items()]})])
    con.execute("""CREATE TABLE events (event_id VARCHAR, title VARCHAR, kind VARCHAR, subkind VARCHAR, entity_id VARCHAR, start_date DATE,
                                        end_date DATE, place VARCHAR, precision VARCHAR, source_id VARCHAR)""")
    con.execute("CREATE TABLE port_disruptions (event_id VARCHAR, port_id VARCHAR, name VARCHAR, hazard VARCHAR, entity_id VARCHAR, start_date DATE, end_date DATE)")
    return con


def event(con, title, kind, sub, entity, place=None):
    con.execute("INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, NULL, ?, 'day', 'emdat')", [title, title, kind, sub, entity, WEEKS[HIT], place])


def measured(con, places):
    for (kind, pid), s in places.items():
        con.executemany("INSERT INTO traffic_weekly VALUES (?, ?, ?, ?, ?, NULL, ?, ?)",
                        [(kind, pid, s["entity"], w, float(v), 50.0, float(v) / 50.0) for w, v in zip(s["weeks"], s["v"])])
    cols = [c[0] for c in con.execute("DESCRIBE traffic_impacts").fetchall()]
    return [dict(zip(cols, r)) for r in P._impacts(con, places)]


def test_only_events_that_could_stop_ships_and_only_where_they_were(con):
    places = {("port", k): series(e, 50, 0.6) for k, (_, e) in PORTS.items()}
    places |= {("chokepoint", "c1"): series(None, 60, 0.5), ("chokepoint", "c2"): series(None, 60, 0.5)}
    event(con, "Internet outage (2 hours)", "outage", "detected", "CHN")
    event(con, "Shopping mall", "disaster", "fire (miscellaneous)", "CHN")
    event(con, "Landslide", "disaster", "landslide (wet)", "CHN", "Sichuan province")
    event(con, "Typhoon Gaemi", "disaster", "tropical cyclone", "CHN", "Shanghai, Zhejiang")
    event(con, "Chemical plant blast", "disaster", "explosion (industrial)", "CHN", "Tianjin")
    event(con, "Two Baltic Sea data cables cut", "infrastructure", "cable", "SWE")
    event(con, "Storm", "disaster", "storm (general)", "SWE", "Goteborg")
    event(con, "Russia vs Ukraine", "conflict", "interstate", "UKR")
    event(con, "Ever Given blocks the Suez Canal", "infrastructure", "canal", "EGY")
    event(con, "Earthquake off Taiwan", "disaster", "ground movement", "TWN", "Taiwan")
    con.execute("INSERT INTO port_disruptions VALUES ('9', 'p2', 'MOLAVE-23', 'cyclone', 'PHL', ?, ?)", [WEEKS[HIT], WEEKS[HIT]])
    got = {(r["title"], r["hazard"], r["place_name"], r["entity_id"]) for r in measured(con, places)}
    assert got == {("Typhoon Gaemi", "cyclone", "Shanghai", "CHN"), ("Chemical plant blast", "accident", "Tianjin Xin Gang", "CHN"),
                   ("Storm", "cyclone", "Göteborg", "SWE"), ("Russia vs Ukraine", "war", "Odessa", "UKR"),
                   ("Ever Given blocks the Suez Canal", "blocked", "Suez Canal", "EGY"),
                   ("Cyclone Molave", "cyclone", "Ningbo", "CHN")}  # the port's own country, not where the storm was listed


def test_a_fall_within_a_ports_own_ups_and_downs_is_not_clear(con):
    event(con, "Storm", "disaster", "storm (general)", "SWE", "Goteborg")
    event(con, "Typhoon Gaemi", "disaster", "tropical cyclone", "CHN", "Shanghai")
    rows = {r["place_id"]: r for r in measured(con, {("port", "p3"): series("SWE", 50, 0.3, wobble=0.15), ("port", "p1"): series("CHN", 50, 0.3, wobble=0.02)})}
    assert rows["p3"]["worst_pct"] < -20 and rows["p1"]["worst_pct"] < -20
    assert (rows["p3"]["clear"], rows["p1"]["clear"]) == (False, True)


def test_worst_week_is_looked_for_until_the_week_after_the_event():
    v = np.full(len(WEEKS), 100.0)
    v[HIT + 1], v[HIT + 3] = 70, 40  # the fall three weeks later is something else
    got = P.impact(v, None, HIT, HIT)
    assert (got["worst_i"], got["worst_pct"]) == (HIT + 1, -30)
    assert P.impact(v, None, HIT, HIT + 2)["worst_i"] == HIT + 3  # unless the event was still going


def test_ships_that_never_come_back_count_as_lost_only_near_the_event():
    v = np.full(52 * 5, 50.0)
    v[HIT:] = 30.0  # down for good from the week of a storm that took days
    got = P.impact(v, None, HIT, HIT)
    assert got["rec"] is None
    assert got["lost"] == pytest.approx(20 * (1 + P.LOST_AFTER))
