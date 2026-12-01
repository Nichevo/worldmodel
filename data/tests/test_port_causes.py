"""Port strikes, weather at ports and the weeks they coincide with (port_causes.py, connectors/port_weather.py)."""

from datetime import date, timedelta

import duckdb
import numpy as np

from worldmodel_contract import catalogue
from worldmodel_data import port_causes, port_pressure
from worldmodel_data.connectors.port_weather import daily_rows, pick_ports, spans, weight

PORTS = [{"id": "p1", "name": "Port of Felixstowe", "country": "GBR", "lat": 51.95, "lon": 1.32},
         {"id": "p2", "name": "Vancouver (BC)", "country": "CAN", "lat": 49.29, "lon": -123.11},
         {"id": "p3", "name": "Auckland", "country": "NZL", "lat": -36.84, "lon": 174.78}]


def test_catalogue_is_well_formed():
    d = catalogue.port_labour()
    assert len(d["strikes"]) >= 10 and all(s["start"] <= s["end"] for s in d["strikes"])
    ila = next(a for a in d["agreements"] if a["id"] == "us_ila_usmx")
    assert ila["end"] == "2030-09-30" and ila["past"][-1]["strike"] is True
    assert d["agreements"][0]["end"] <= d["agreements"][1]["end"]  # ending soonest first, unknown last


def test_typed_in_strikes_match_portwatch_names():
    strikes = [{"id": "s1", "title": "Felixstowe strike", "country": "GBR", "kind": "strike", "start": "2022-08-21",
                "end": "2022-08-29", "approx": False, "ports": ["Felixstowe", "Harwich"]},
               {"id": "s2", "title": "BC strike", "country": "CAN", "kind": "strike", "start": "2023-07-01", "end": "2023-07-13",
                "approx": False, "ports": ["Vancouver"]}]
    got, missed = port_causes.list_strikes(PORTS, strikes)
    assert [(g["strike_id"], g["port_id"]) for g in got] == [("s1", "p1"), ("s2", "p2")]
    assert missed == ["Harwich (GBR)"] and got[0]["end_date"] == date(2022, 8, 29)


def test_acled_port_strikes_need_workers_a_stoppage_and_a_port():
    d = date(2024, 3, 4)
    events = [
        (d, -36.85, 174.77, "Members of the Maritime Union held a strike at the Ports of Auckland over pay.", "Labour Group (New Zealand)", "Auckland"),
        (d + timedelta(days=5), -36.84, 174.80, "Port workers continued their strike.", None, "Auckland"),
        (d + timedelta(days=30), -36.84, 174.80, "Port workers walked out again.", None, "Auckland"),
        (d, -36.85, 174.77, "Teachers held a strike in central Auckland.", None, "Auckland"),        # not port workers
        (d, -36.85, 174.77, "Port workers marched against job cuts.", None, "Auckland"),             # no stoppage
        (d, -38.0, 176.0, "Port workers went on strike.", None, "Elsewhere"),                         # too far from a port
    ]
    got = port_causes.acled_strikes(PORTS, events)
    assert [(g["port_id"], g["start_date"], g["end_date"]) for g in got] == [
        ("p3", d, d + timedelta(days=5)), ("p3", d + timedelta(days=30), d + timedelta(days=30))]


def test_strike_measured_like_a_storm():
    con = duckdb.connect()
    con.execute(port_pressure.WEEKLY_DDL)
    con.execute(port_pressure.IMPACTS_DDL)
    start = date(2021, 1, 4)
    weeks = [start + timedelta(days=7 * i) for i in range(52 * 3)]
    v = np.full(len(weeks), 100.0)
    hit = weeks.index(date(2023, 7, 3))
    v[hit], v[hit + 1] = 30.0, 60.0
    con.executemany("INSERT INTO traffic_weekly VALUES ('port', 'p2', 'CAN', ?, ?, NULL, 100, ?)",
                    [(w, float(x), float(x) / 100) for w, x in zip(weeks, v)])
    st = {"strike_id": "s2", "port_id": "p2", "port_name": "Vancouver", "entity_id": "CAN", "start_date": date(2023, 7, 1),
          "end_date": date(2023, 7, 13), "title": "BC strike"}
    rows = port_causes._strike_impacts(con, [st])
    assert len(rows) == 1
    r = rows[0]
    assert r[2] == "strikes" and r[4] == "strike" and r[12] == -70.0 and r[14] == 110.0


def test_weather_parts_and_ports():
    sp = spans(date(2026, 12, 1))
    assert sp[0][0] == "2026-recent" and sp[0][3] is False and sp[-1][0] == "2019"
    assert ("2026-q3", date(2026, 7, 1), date(2026, 9, 30), True) in sp
    assert weight(date(2024, 1, 1), date(2024, 12, 31)) > 26 and weight(date(2024, 1, 1), date(2024, 1, 5)) == 1.0
    ports = [{"id": f"x{i}", "iso3": "USA" if i < 30 else "CHN", "lat": 1, "lon": 1, "calls": (500 if i < 30 else 1000) - i} for i in range(60)]
    got = pick_ports(ports + [{"id": "nz", "iso3": "NZL", "lat": 1, "lon": 1, "calls": 5}], ["NZL", "USA"], 20)
    assert got[0]["id"] == "nz" and len(got) == 20 and sum(p["iso3"] == "USA" for p in got) == 15
    rows = daily_rows("p", {"daily": {"time": ["2024-01-01"], "wind_gusts_10m_max": [61.2], "precipitation_sum": [0.4]}},
                      {"daily": {"time": ["2024-01-01"], "wave_height_max": [None]}})
    assert rows == {"2024-01-01": [61.2, 0.4, None]}
