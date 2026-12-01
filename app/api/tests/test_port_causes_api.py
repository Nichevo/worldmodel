"""Port slowdowns by cause and Strike watch, against a copy of the sample warehouse with a ports
layer, cause weeks, port weather, strikes and a port workers' protest added."""

import json
import shutil
from datetime import date, timedelta

import duckdb
import pytest
from fastapi.testclient import TestClient

from worldmodel_api import core, main, port_causes, predictions
from worldmodel_api.warehouse import SAMPLE, Warehouse

TODAY = date(2026, 12, 1)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    db = tmp_path / "w.duckdb"
    shutil.copy(SAMPLE, db)
    con = duckdb.connect(str(db))
    feats = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
              "properties": {"id": pid, "name": name, "country": cc}}
             for pid, name, cc, lat, lon in [("port1", "Vancouver (BC)", "CAN", 49.29, -123.1), ("port2", "Prince Rupert", "CAN", 54.3, -130.3),
                                            ("port3", "Auckland", "NZL", -36.84, 174.77)]]
    con.execute("INSERT INTO layers VALUES ('ports', 'Ports', '', 'point', 'portwatch', 'v1', 3, ?)",
                [json.dumps({"type": "FeatureCollection", "features": feats})])
    start = date(2024, 1, 1)
    rows = []
    for i in range(100):
        w = start + timedelta(days=7 * i)
        for pid, cc in (("port1", "CAN"), ("port3", "NZL")):
            d = dict(strike=0, storm=0, wind=0, swell=0, rain=0, holiday=0)
            value, cause = 98.0, "none"
            if pid == "port1" and i == 10:
                d["strike"], value, cause = 7, 30.0, "strike"      # a whole week struck: 70 of 100 lost
            if pid == "port1" and i == 20:
                d["wind"], value, cause = 2, 90.0, "weather"       # two gale days: 10 lost
            if pid == "port3" and i == 30:
                d["holiday"], value, cause = 1, 95.0, "holiday"
            rows.append((pid, cc, w, value, 100.0, 100.0 - value, *d.values(), cause))
    con.executemany("INSERT INTO port_cause_weeks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    con.executemany("INSERT INTO port_weather VALUES ('port1', ?, ?, 3, 2.5, 'port_weather', 'v1')",
                    [(date(2024, 5, 20), 75.0), (date(2024, 5, 21), 20.0), (date(2024, 3, 10), 15.0)])
    con.executemany("INSERT INTO port_strikes VALUES (?, ?, ?, ?, 'CAN', ?, ?, 'strike', 'BC port strike', false, NULL)", [
        ("ca_x", "list", "port1", "Vancouver (BC)", date(2024, 3, 11), date(2024, 3, 17)),
        ("ca_x", "list", "port2", "Prince Rupert", date(2024, 3, 11), date(2024, 3, 17)),
        ("acled_1", "acled", "port1", "Vancouver (BC)", TODAY - timedelta(days=20), TODAY - timedelta(days=19))])
    con.execute("""INSERT INTO traffic_impacts VALUES ('strike:ca_x|port:port1', 'strike:ca_x', 'strikes', 'BC port strike', 'strike', 'CAN',
        DATE '2024-03-11', DATE '2024-03-17', 'port', 'port1', 'Vancouver (BC)', 100, -70, DATE '2024-03-11', 70, NULL, 12, NULL, true, '[]')""")
    con.execute("""INSERT INTO conflict_events (event_id, entity_id, day, kind, lat, lon, actors, note, source_id, vintage)
        VALUES ('a1', 'NZL', ?, 'protest', -36.85, 174.8, 'Maritime Union of New Zealand', 'Port workers rallied over pay', 'acled', 'v1')""",
                [TODAY - timedelta(days=10)])
    con.close()
    core.warehouse = Warehouse(str(db))
    yield TestClient(main.app)
    core.warehouse = Warehouse(str(SAMPLE))


def test_causes_and_costs(client):
    got = client.get("/api/v1/transport/pressure/causes").json()
    by = {p["id"]: p for p in got["ports"]}
    assert set(by) == {"port1"}  # only ports with weather or a strike when none are asked for
    p1 = by["port1"]
    assert p1["name"] == "Vancouver (BC)" and p1["lost"] == 70 + 10 + 98 * 2
    assert p1["by"]["strike"] == 0.7 and p1["by"]["weather"] == 0.1 and p1["days"]["strike"] == 7 and p1["weather"]
    both = client.get("/api/v1/transport/pressure/causes", params={"port": ["port1", "port3"]}).json()
    assert {p["id"] for p in both["ports"]} == {"port1", "port3"}
    nz = client.get("/api/v1/transport/pressure/causes", params={"entity": "NZL", "port": ["port3"]}).json()
    assert [p["id"] for p in nz["ports"]] == ["port3"]
    cost = {r["cause"]: r for r in got["costs"]["rows"]}
    assert cost["strike"]["per_day_pct"] == 70.0 and cost["strike"]["weeks"] == 1 and cost["strike"]["recover_days"] == 12
    assert cost["wind"]["per_day_pct"] == 35.0 and cost["holiday"]["per_day_pct"] == 35.0
    assert got["costs"]["ordinary_pct"] == 2.0
    one = client.get("/api/v1/transport/pressure/port/port1").json()
    assert {(w["week"], w["cause"]) for w in one["cause_weeks"]} == {("2024-03-11", "strike"), ("2024-05-20", "weather")}


def test_chance_rule():
    a = {"past": [{"ended": "2023-03-31", "strike": True}], "status": "ballot", "end": "2026-03-31"}
    p, why = port_causes.chance(a, {"recent_strikes": 0, "protests": 2}, TODAY)
    assert p == 0.15 + 0.15 + 0.20 + 0.05 + 0.10 and len(why) == 5 and port_causes.level(p) == "high"
    far = {"past": [], "status": "settled", "end": "2030-09-30"}
    assert port_causes.chance(far, {}, TODAY)[0] == 0.07 and port_causes.level(0.08) == "low"
    hot = {"past": [{"strike": True}], "status": "notice", "end": "2026-01-01"}
    assert port_causes.chance(hot, {"recent_strikes": 1}, TODAY)[0] == 0.85  # capped
    assert port_causes.level(0.25) == "medium"


def test_strike_watch(client):
    got = port_causes.strike_watch(main.rows, TODAY)
    ag = {a["id"]: a for a in got["agreements"]}
    bc = ag["ca_ilwu_bcmea"]
    assert bc["port_ids"] == ["port1", "port2"] and bc["missing_ports"] == []
    assert bc["signals"]["recent_strikes"] == 1 and any("struck" in w for w in bc["why"])
    assert ag["nz_poal_mua"]["signals"]["protests"] == 1 and ag["nz_poal_mua"]["port_ids"] == ["port3"]
    assert ag["nz_tauranga_unions"]["missing_ports"] == ["Tauranga"]
    ends = [a["end"] for a in got["agreements"]]
    assert ends.index(None) > max(i for i, e in enumerate(ends) if e)  # unknown ends last
    assert got["past_struck"] >= 5 and got["past_rounds"] > got["past_struck"]
    s = {x["strike_id"]: x for x in got["strikes"]}
    assert s["ca_x"]["ports"] == ["Prince Rupert", "Vancouver (BC)"] and s["ca_x"]["lost_calls"] == 70
    assert client.get("/api/v1/transport/strike-watch").json()["agreements"]


def test_strike_call_settles(client):
    p = predictions.save({"question": "Will BC ports strike?", "kind": "binary", "chance": 0.3, "who_kind": "app",
                         "due": "2027-09-30", "strike_key": "ca_ilwu_bcmea"})
    assert p["strike_key"] == "ca_ilwu_bcmea"
    assert port_causes.strike_happened(main.rows, "ca_ilwu_bcmea", "2024-01-01", "2024-12-31") is True
    assert port_causes.strike_happened(main.rows, "us_ila_usmx", "2024-01-01", "2024-12-31") is None  # no US ports here
    assert not predictions.check(main.rows, TODAY)  # the strike 20 days ago came before the call was made
    calls = predictions._read("predictions.json")
    calls[0]["created_at"] = "2026-10-01T00:00:00Z"  # made before it: settles yes at once
    predictions._write("predictions.json", calls)
    settled = predictions.check(main.rows, TODAY)
    assert [c["id"] for c in settled] == [p["id"]] and settled[0]["outcome"]["actual"] is True


def test_ship_days(client):
    from datetime import datetime, timezone
    at = lambda d: datetime(d.year, d.month, d.day, 6, tzinfo=timezone.utc).timestamp()  # noqa: E731
    calls = [{"arr_at": at(date(2024, 5, 20)), "arr_late_h": 30, "stay_h": 40},
             {"arr_at": at(date(2024, 5, 21)), "arr_late_h": 1, "stay_h": 20},
             {"arr_at": at(date(2024, 3, 12)), "arr_late_h": 50, "stay_h": 90},
             {"arr_at": at(date(2024, 1, 1)), "arr_late_h": 0, "stay_h": 10}]  # no weather kept that day: left out
    got = port_causes.ship_days(main.rows, 49.3, -123.11, calls, 24)
    assert got["port"]["id"] == "port1" and got["weather_days"] == 3
    g = {x["kind"]: x for x in got["groups"]}
    assert g["gale"] == {**g["gale"], "calls": 1, "late_pct": 100.0, "stay_median_h": 40.0}
    assert g["strike"]["calls"] == 1 and g["calm"]["calls"] == 1 and g["calm"]["late_pct"] == 0.0
    assert port_causes.ship_days(main.rows, 0.0, 0.0, calls) is None  # no PortWatch port near


def test_port_and_chokepoint_cards(client, tmp_path):
    con = duckdb.connect(str(tmp_path / "w.duckdb"))
    today = date.today()
    start = today - timedelta(days=today.weekday() + 7 * 60)
    weeks = []
    for i in range(60):
        w = start + timedelta(days=7 * i)
        v = 100.0 if i < 56 else 80.0  # the last four weeks 20% down
        weeks.append(("port", "port1", "CAN", w, v, None, 100.0, v / 100))
    con.executemany("INSERT INTO traffic_weekly VALUES (?, ?, ?, ?, ?, ?, ?, ?)", weeks)
    con.execute("INSERT INTO port_cause_weeks VALUES ('port1', 'CAN', ?, 80, 100, 20, 0, 0, 2, 0, 0, 0, 'weather')",
                [start + timedelta(days=7 * 58)])
    con.execute("INSERT INTO port_links VALUES ('port1', 'port2', 2.0, 9000, 0.2, 'portwatch', 'v1')")
    con.executemany("INSERT INTO chokepoint_traffic VALUES ('chokepoint9', 'Test Strait', ?, ?, ?, 0, 0, 0, 1000, 'portwatch', 'v1')",
                    [(today - timedelta(days=d), 40.0 if d < 300 else 80.0, 10.0 if d < 300 else 20.0) for d in range(0, 420)])
    con.close()
    predictions.save({"question": "Will BC ports strike?", "kind": "binary", "chance": 0.3, "who_kind": "app",
                      "due": "2027-09-30", "strike_key": "ca_ilwu_bcmea"})
    c = client.get("/api/v1/transport/card/port/port1").json()
    assert c["name"] == "Vancouver (BC)" and c["now"]["vs_normal"] == -20.0 and len(c["weeks"]) == 48
    assert c["why"]["days"] == {"wind": 2} and c["bands"][-1]["cause"] == "weather"
    assert c["links"][0]["name"] == "Prince Rupert" and c["links"][0]["share"] == 20.0
    assert c["strike"]["id"] == "ca_ilwu_bcmea" and c["strike"]["call"]["chance"] == 0.3
    assert c["goods"] is None and c["live"] is None  # nothing kept for these: left out
    near = client.get("/api/v1/transport/card/near", params={"lat": 49.3, "lon": -123.11}).json()
    assert near["id"] == "port1" and near["km"] < 2
    assert client.get("/api/v1/transport/card/near", params={"lat": 0, "lon": 0}).json() is None
    k = client.get("/api/v1/transport/card/chokepoint/chokepoint9", params={"name": "Test Strait"}).json()
    assert k["name"] == "Test Strait" and k["now"]["now"] == 40.0 and k["now"]["change"] == -50.0
    assert {r["kind"] for r in k["by_kind"]} == {"container", "tankers", "dry_bulk", "cargo", "capacity"}
    assert k["weeks"] and k["leans"] == []


def test_port_card_live_part():
    import time

    from worldmodel_api import port_card
    now = time.time()
    hist = {"port": {"id": "NZTRG", "name": "Tauranga", "list": True}, "days": 90,
            "summary": {"arrivals": 10, "arr_late": 3, "arr_early": 1, "stay_median_h": 38.0, "in_port_now": 2},
            "coming": [{"ship": "A", "arr_now": now + 3600, "arr_late_h": 5}, {"ship": "B", "arr_now": now + 7200, "arr_late_h": 0},
                       {"ship": "C", "arr_now": now + 5 * 86400}]}
    got = port_card.live_part(hist)
    assert got["on_time_pct"] == 60 and got["due_count"] == 2 and got["due_late"] == 1 and got["due"][0]["ship"] == "A"
    assert port_card.live_part({"port": None}) is None


def test_airport_card_answers_with_what_is_kept(client):
    got = client.get("/api/v1/transport/card/airport", params={"code": "NZAA,AKL", "lat": -37.0, "lon": 174.8}).json()
    assert got["codes"] == ["NZAA", "AKL"] and set(got) >= {"busy", "routes", "years", "lateness", "skill"}
    assert got["routes"] is None and got["lateness"] is None  # nothing counted or looked up here
