"""Port watch and Sea lane watch against a copy of the sample warehouse with weekly figures for
three ports and two chokepoints, past hits, weather weeks, fighting near one lane, a storm alert
and a made-up forecast (nothing is read from the internet)."""

import json
import shutil
from datetime import date, timedelta

import duckdb
import pytest
from fastapi.testclient import TestClient
from worldmodel_api import core, main, predictions, risk_watch
from worldmodel_api.warehouse import SAMPLE, Warehouse

TODAY = date(2026, 12, 2)
LAST = TODAY - timedelta(days=TODAY.weekday()) - timedelta(days=7)  # the last full week stored


def fake_get(url, params):
    n = len(params["latitude"].split(","))
    days = [(TODAY + timedelta(days=i)).isoformat() for i in range(7)]
    if "marine" in url:
        return [{"daily": {"time": days, "wave_height_max": [1.0] * 7}}] * n if n > 1 else {"daily": {"time": days, "wave_height_max": [1.0] * 7}}
    one = {"daily": {"time": days, "wind_gusts_10m_max": [30, 85, 40, 30, 30, 30, 30], "precipitation_sum": [0] * 7}}
    return [one] * n if n > 1 else one


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    db = tmp_path / "w.duckdb"
    shutil.copy(SAMPLE, db)
    con = duckdb.connect(str(db))
    ports = [("p_akl", "Auckland", "NZL", -36.84, 174.77), ("p_hed", "Port Hedland", "AUS", -20.31, 118.58),
             ("p_tiny", "Tiny", "NZL", -45.0, 170.0)]
    chokes = [("c_bab", "Bab el-Mandeb Strait", 12.6, 43.4), ("c_mal", "Malacca Strait", 2.5, 101.4)]

    def layer(lid, feats):
        con.execute("INSERT INTO layers VALUES (?, ?, '', 'point', 'portwatch', 'v1', ?, ?)",
                    [lid, lid, len(feats), json.dumps({"type": "FeatureCollection", "features": feats})])
    layer("ports", [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
                     "properties": {"id": i, "name": n, "country": c}} for i, n, c, lat, lon in ports])
    layer("chokepoints", [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
                           "properties": {"id": i, "name": n}} for i, n, lat, lon in chokes])
    rows = []
    start = LAST - timedelta(days=7 * 330)
    for i in range(331):
        w = start + timedelta(days=7 * i)
        recent = i >= 331 - 4
        # Auckland: 100 a week, disrupted one December week in 2023 and 2024, below normal now
        v = 50.0 if (w.month == 12 and w.day <= 7 and w.year in (2023, 2024)) else 86.0 if recent else 100.0
        rows.append(("port", "p_akl", "NZL", w, v, 1000.0 * v, 100.0, v / 100.0))
        rows.append(("port", "p_hed", "AUS", w, 40.0, 5e6, 40.0, 1.0))
        rows.append(("port", "p_tiny", "NZL", w, 3.0, 10.0, 3.0, 1.0))
        # Bab el-Mandeb: 60 a day-week until 2024, then 25 (normal catches up, usual years do not)
        bv = 60.0 if w < date(2024, 1, 1) else 25.0
        bn = 60.0 if w < date(2024, 3, 1) else 25.0
        rows.append(("chokepoint", "c_bab", None, w, bv, None, bn, bv / bn))
        rows.append(("chokepoint", "c_mal", None, w, 230.0, None, 230.0, 1.0))
    # a few below-normal weeks elsewhere that turned into disrupted ones, so momentum has cases
    con.executemany("INSERT INTO traffic_weekly VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
    extra = []
    for k in range(25):
        base = date(2020, 1, 6) + timedelta(days=7 * 6 * k)
        for j, r in enumerate((0.85, 0.7, 0.7, 0.7, 0.7, 0.7, 1.0)):
            extra.append(("port", f"x{k}", "FRA", base + timedelta(days=7 * j), 100 * r, None, 100.0, r))
    con.executemany("INSERT INTO traffic_weekly VALUES (?, ?, ?, ?, ?, ?, ?, ?)", extra)
    con.execute("""INSERT INTO traffic_impacts VALUES ('i1', 'portwatch:1', 'portwatch', 'Cyclone Gabrielle', 'cyclone', 'NZL',
        DATE '2023-02-13', DATE '2023-02-17', 'port', 'p_akl', 'Auckland', 100, -50, DATE '2023-02-13', 60, NULL, 9, NULL, true, '[]')""")
    con.executemany("INSERT INTO port_weather VALUES ('p_akl', ?, 70, 0, 1, 'port_weather', 'v1')", [(date(2024, 1, 1),)])
    cw = []
    for i in range(60):
        w = date(2024, 1, 1) + timedelta(days=7 * i)
        wind = 1 if i % 6 == 0 else 0
        value = 60.0 if wind and i % 12 == 0 else 99.0
        cw.append(("p_akl", "NZL", w, value, 100.0, 100 - value, 0, 0, wind, 0, 0, 0, "weather" if wind else "none"))
    con.executemany("INSERT INTO port_cause_weeks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", cw)
    con.executemany("""INSERT INTO conflict_events (event_id, entity_id, day, kind, lat, lon, source_id, vintage)
                       VALUES (?, 'YEM', ?, 'explosion', 13.0, 43.2, 'acled', 'v1')""",
                    [(f"e{i}", TODAY - timedelta(days=5 + i)) for i in range(8)])
    con.close()
    core.warehouse = Warehouse(str(db))
    risk_watch._cache.clear()
    risk_watch._WATCH.clear()
    monkeypatch.setattr(risk_watch, "_http_get", fake_get)
    monkeypatch.setattr(risk_watch, "_today", lambda: TODAY)
    from worldmodel_api import disasters
    monkeypatch.setattr(disasters, "gdacs_recent", lambda days=10, *a, **k: {"rows": [
        {"kind": "TC", "alert": "orange", "name": "Test", "lat": -18.0, "lon": 116.0, "when": TODAY.isoformat(), "to": TODAY.isoformat()}]})
    yield TestClient(main.app)
    core.warehouse = Warehouse(str(SAMPLE))
    risk_watch._cache.clear()
    risk_watch._WATCH.clear()


def test_port_watch(client):
    got = client.get("/api/v1/transport/watch", params={"kind": "port", "view": "all", "limit": 50}).json()
    by = {r["id"]: r for r in got["rows"]}
    akl, hed, tiny = by["p_akl"], by["p_hed"], by["p_tiny"]
    assert tiny["chance"] is None and tiny["status"] is None and "not enough" in tiny["note"]
    assert akl["status"] == "below" and akl["vs_normal"] == -14.0
    parts = {p["part"]: p for p in akl["parts"]}
    assert set(parts) >= {"base", "falling", "weather"}
    assert parts["falling"]["p"] == 1.0  # every made-up dip this deep went on to a disrupted week
    assert "gusts of 60 km/h" in parts["weather"]["label"] and parts["weather"]["p"] > 0
    assert any(t.startswith("Gales forecast") for t in akl["tags"])
    assert akl["region"] == "oceania" and akl["impact"]["lost"] == 60 and akl["impact"]["days"] == 9
    assert {p["part"] for p in hed["parts"]} >= {"base", "storm"}
    assert any("Cyclone" in t for t in hed["tags"])
    assert got["tiles"]["below"] == 1 and got["tiles"]["total"] >= 3 and got["tiles"]["judged"] == got["tiles"]["total"] - 1
    top = client.get("/api/v1/transport/watch", params={"kind": "port"}).json()
    assert all(r["chance"] is not None for r in top["rows"])
    mine = client.get("/api/v1/transport/watch", params={"kind": "port", "view": "mine", "limit": 50}).json()
    assert {r["entity_id"] for r in mine["rows"]} <= {"NZL", "AUS", "GBR", "USA"}
    oce = client.get("/api/v1/transport/watch", params={"kind": "port", "view": "all", "region": "oceania", "limit": 50}).json()
    assert {r["id"] for r in oce["rows"]} == {"p_akl", "p_hed", "p_tiny"}


def test_lane_watch(client):
    got = client.get("/api/v1/transport/watch", params={"kind": "chokepoint", "view": "all"}).json()
    by = {r["id"]: r for r in got["rows"]}
    bab, mal = by["c_bab"], by["c_mal"]
    assert bab["status"] == "disrupted" and bab["basis"] == "usual" and bab["vs_normal"] == 0.0
    assert bab["main"] and "Cape of Good Hope" in bab["detour"]
    assert {p["part"] for p in bab["parts"]} >= {"falling", "conflict"}
    assert "chance it is still disrupted" in bab["note"]
    assert mal["status"] == "normal" and mal["level"] == "low"
    main_ = client.get("/api/v1/transport/watch", params={"kind": "chokepoint", "view": "main"}).json()
    assert {r["id"] for r in main_["rows"]} == {"c_bab", "c_mal"}


def test_each_kind_is_judged_on_its_own_last_four_weeks():
    """Ports a week behind the lanes used to have three weeks set against four, so most looked a quarter down."""
    con = duckdb.connect()
    con.execute("""CREATE TABLE traffic_weekly (place_kind VARCHAR, place_id VARCHAR, entity_id VARCHAR, week DATE,
                   value DOUBLE, tonnes DOUBLE, normal DOUBLE, ratio DOUBLE)""")
    rows = []
    for i in range(330):
        lane_week = LAST - timedelta(days=7 * i)
        port_week = lane_week - timedelta(days=7)
        years = i // 52  # 0: this year
        rows.append(("chokepoint", "lane", None, lane_week, 70.0 if years == 0 else 100.0, None, 70.0 if years == 0 else 100.0, 1.0))
        rows.append(("port", "steady", "SGP", port_week, 100.0, 1.0, 100.0, 1.0))
        rows.append(("port", "slower", "CHN", port_week, 70.0 if years == 0 else 100.0, 1.0, 70.0 if years == 0 else 100.0, 1.0))
        rows.append(("port", "shut", "UKR", port_week, 25.0 if years == 0 else 100.0, 1.0, 25.0 if years == 0 else 100.0, 1.0))
        rows.append(("port", "falling", "ARE", port_week, 80.0 if i < 4 else 100.0, 1.0, 100.0, 1.0))
    con.executemany("INSERT INTO traffic_weekly VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)

    def q(sql, params):
        cur = con.execute(sql, params)
        return [dict(zip([c[0] for c in cur.description], r)) for r in cur.fetchall()]
    got = risk_watch.standing(q)
    port = {k[1]: v for k, v in got.items() if k[0] == "port"}
    assert port["steady"]["now_weekly"] == 100 and port["steady"]["status"] == "normal"
    assert port["slower"]["status"] == "normal" and round(port["slower"]["long"], 2) == 0.7  # told, but not a disruption
    assert port["shut"]["status"] == "disrupted" and port["shut"]["basis"] == "usual"
    assert port["falling"]["status"] == "below" and port["falling"]["basis"] == "normal"
    lane = got[("chokepoint", "lane")]
    assert lane["status"] == "disrupted" and lane["basis"] == "usual"
    assert date.fromisoformat(lane["as_of"]) - date.fromisoformat(port["steady"]["as_of"]) == timedelta(days=7)


def test_join_and_levels():
    assert risk_watch.join([0.09, 0.48, 0.10]) == pytest.approx(0.574, abs=1e-3)
    assert risk_watch.join([0.99, 0.99]) == risk_watch.CAP
    assert [risk_watch.level(p) for p in (0.1, 0.25, 0.5)] == ["low", "medium", "high"]
    assert risk_watch.impact_level(3) == "Small" and risk_watch.impact_level(40) == "Severe"


def test_logged_call_settles(client):
    p = predictions.save({"question": "Will Auckland have a disrupted week?", "kind": "binary", "who_kind": "app", "who": "Worldmodel",
                         "chance": 0.3, "due": (LAST + timedelta(days=6)).isoformat(), "disrupt_key": "port:p_akl:hit",
                         "made": "2023-11-20"})
    p["created_at"] = "2023-11-20T00:00:00"
    predictions._write("predictions.json", [p])
    settled = predictions.check(core.rows, TODAY)
    assert [s["outcome"]["actual"] for s in settled] == [True]
    q = predictions.save({"question": "Bab still disrupted?", "kind": "binary", "who_kind": "app", "who": "Worldmodel", "chance": 0.9,
                         "due": (LAST + timedelta(days=6)).isoformat(), "disrupt_key": "chokepoint:c_bab:still",
                          "made": "2026-11-01"})
    assert q["disrupt_key"] == "chokepoint:c_bab:still"
    assert risk_watch.disrupted_between(core.rows, "chokepoint", "c_bab", "2026-11-01", (LAST + timedelta(days=6)).isoformat(), "still") is True
