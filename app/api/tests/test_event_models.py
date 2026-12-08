"""Forecasts of events: fighting next month, coup chances, aftershocks, fires next week and prices in three
months, each made again from the past, saved with its reasons, and settled when what came is known."""

import json
import math
import random
from datetime import date, datetime, timedelta, timezone

import duckdb
import pytest

from worldmodel_api import calls as C
from worldmodel_api import event_models as EM
from worldmodel_api import forecast_scores as S


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    EM._tries.clear()
    C._cache.clear()


def warehouse() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("""CREATE TABLE conflict_events (event_id VARCHAR, entity_id VARCHAR, day DATE, kind VARCHAR, deaths DOUBLE,
                   source_id VARCHAR, lat DOUBLE, lon DOUBLE)""")
    con.execute("""CREATE TABLE conflict_forecasts (entity_id VARCHAR, month DATE, deaths DOUBLE, chance_25 DOUBLE, kind VARCHAR)""")
    con.execute("""CREATE TABLE events (event_id VARCHAR, entity_id VARCHAR, kind VARCHAR, subkind VARCHAR, start_date DATE)""")
    con.execute("CREATE TABLE entities (entity_id VARCHAR, type VARCHAR, name VARCHAR, short_name VARCHAR)")
    con.execute("""CREATE TABLE indicators (indicator_id VARCHAR, name VARCHAR, unit VARCHAR, decimals INTEGER, bound_min DOUBLE,
                   bound_max DOUBLE, frequency VARCHAR)""")
    con.execute("CREATE TABLE indicator_sources (indicator_id VARCHAR, source_id VARCHAR, rank INTEGER)")
    con.execute("""CREATE TABLE series (entity_id VARCHAR, indicator_id VARCHAR, source_id VARCHAR, period_start DATE, freq VARCHAR,
                   status VARCHAR, variant VARCHAR, breakdown VARCHAR, value DOUBLE)""")
    con.execute("CREATE TABLE layers (layer_id VARCHAR, geojson VARCHAR)")
    return con


def qf(con):
    def q(sql, params=None):
        cur = con.execute(sql, params or [])
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    return q


def test_fighting_months_take_the_larger_source_and_forecast_with_a_range():
    con = warehouse()
    rnd = random.Random(1)
    rows = []
    d0 = date(2022, 1, 1)
    for i in range(48):  # four years of months; deaths around 100 in SDN, quiet in NZL
        m = date(d0.year + (d0.month - 1 + i) // 12, (d0.month - 1 + i) % 12 + 1, 10)
        n = max(0, int(100 * math.exp(rnd.gauss(0, 0.4))))
        rows.append((f"u{i}", "SDN", m, "state", n, "ucdp_ged", 15.0, 30.0))
        rows.append((f"a{i}", "SDN", m, "battle", n // 2, "acled", 15.0, 30.0))
        rows.append((f"p{i}", "SDN", m, "protest", 999, "acled", 15.0, 30.0))  # protests are not fighting
    rows.append(("end", "NZL", date(2025, 12, 31), "protest", 0, "acled", 0.0, 0.0))
    con.executemany("INSERT INTO conflict_events VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
    con.execute("INSERT INTO conflict_forecasts VALUES ('SDN', '2026-01-01', 80, 0.9, 'sb')")
    q = qf(con)
    by, last = EM.monthly_deaths(q)
    assert EM.ym(last) == "2025-12"
    assert by["SDN"][EM.mk("2022-01")] == rows[0][4]  # UCDP's, the larger; not the protests
    now = EM.fighting_now(q)
    assert len(now) == 1 and now[0]["t"] == "2026-01" and now[0]["lo"] < now[0]["f"] < now[0]["hi"]
    assert now[0]["base"] == {"last": by["SDN"][last], "views": 80.0} and any("ViEWS" in w for w in now[0]["why"])
    bt = EM.fighting_backtest(q, {}, S.table)
    assert bt["n"] > 30 and bt["pooled"][0]["cover"] is not None
    # what came, by country and month
    assert EM.fighting_actuals(q)[("SDN", "2025-12")] == by["SDN"][last]


def _coups(con, rnd):
    ents = [f"C{i:02d}" for i in range(60)]
    for e in ents:
        poor = int(e[1:]) < 20
        con.execute("INSERT INTO entities VALUES (?, 'country', ?, ?)", [e, e, e])
        for y in range(1955, 2026):
            inc = 800 if poor else 20000
            con.execute("INSERT INTO series VALUES (?, 'gdp_per_capita_usd', 'wb', ?, 'A', 'E', 'central', '', ?)", [e, date(y, 1, 1), inc])
            con.execute("INSERT INTO series VALUES (?, 'gdp_growth', 'wb', ?, 'A', 'E', 'central', '', ?)", [e, date(y, 1, 1), rnd.gauss(2, 3)])
            if rnd.random() < (0.08 if poor else 0.003):
                con.execute("INSERT INTO events VALUES (?, ?, 'coup', 'failed', ?)", [f"{e}{y}", e, date(y, 6, 1)])
    for i in ("gdp_per_capita_usd", "gdp_growth"):
        con.execute("INSERT INTO indicators VALUES (?, ?, 'x', 1, NULL, NULL, 'A')", [i, i])
        con.execute("INSERT INTO indicator_sources VALUES (?, 'wb', 1)", [i])
    con.execute("INSERT INTO events VALUES ('late', 'C01', 'coup', 'successful', '2026-03-01')")


def test_coup_chances_are_higher_where_coups_happen_and_settle_late():
    con = warehouse()
    _coups(con, random.Random(2))
    q = qf(con)
    now = EM.coup_now(q, date(2026, 12, 3))
    assert now and all(r["e"] < "C20" for r in now)  # only the poor, coup-prone countries reach 2%
    assert now[0]["t"] == "2027-12" and 0.02 <= now[0]["f"] < 1 and now[0]["base"]["rate"] > 0
    bt = EM.coup_backtest(q, {}, S.table)
    assert bt["n"] > 500 and bt["pooled"][0]["skill"] > 0
    con.execute("DELETE FROM events WHERE entity_id = 'C30'")
    rs = [{"entity": "C01", "origin": "2026-01", "target": "2027-01"}, {"entity": "C30", "origin": "2025-01", "target": "2026-01"},
          {"entity": "C30", "origin": "2026-06", "target": "2027-06"}]
    got = EM.coup_actuals(q, rs, today=date(2026, 12, 3))
    assert got == {("C01", "2027-01"): 1, ("C30", "2026-01"): 0}  # the open window with none yet waits


def test_reasenberg_jones_chances_fall_with_time_and_size():
    p1 = EM.rj_chance(7.0, 5.0, 0.5, 7.5)
    assert 0.5 < p1 < 1
    assert EM.rj_chance(7.0, 5.0, 3, 10) < p1 and EM.rj_chance(6.0, 5.0, 0.5, 7.5) < p1 and EM.rj_chance(7.0, 6.0, 0.5, 7.5) < p1
    assert EM.thresholds(6.2) == [5.0] and EM.thresholds(6.8) == [5.0, 6.0] and EM.thresholds(5.6) == [4.5]
    assert EM.radius_km(6) == 50 and EM.radius_km(8) > 200


def _feed(quakes, now):
    return {"features": [{"id": k, "geometry": {"coordinates": [lon, lat, 10]},
                          "properties": {"mag": mag, "time": int((t - datetime(1970, 1, 1, tzinfo=timezone.utc)).total_seconds() * 1000),
                                         "title": f"M {mag} - {name}"}} for k, t, mag, lat, lon, name in quakes], "days": 30}


def test_aftershock_forecasts_are_made_from_the_feed_and_settled():
    con = warehouse()
    t0 = datetime(2026, 12, 2, 6, tzinfo=timezone.utc)
    now = t0 + timedelta(hours=30)
    cat = {"type": "FeatureCollection", "features": [
        {"geometry": {"coordinates": [166.0, -11.0]}, "properties": {"id": f"old{i}", "mag": 5.1, "date": f"{2018 + i}-03-01"}}
        for i in range(6)]}
    con.execute("INSERT INTO layers VALUES ('earthquakes', ?)", [json.dumps(cat)])
    q = qf(con)
    kept = EM.keep_quakes(_feed([("main", t0, 6.9, -11.0, 166.0, "52 km SSE of Lata, Solomon Islands"),
                                 ("small", t0 + timedelta(hours=2), 5.3, -11.1, 166.1, "near Lata")], now), now)
    rows = EM.aftershock_now(q, kept, now=now, country_of=lambda lon, lat: "SLB")
    assert {r["measure"] for r in rows} == {"m5|main", "m6|main"}
    m5 = next(r for r in rows if r["measure"] == "m5|main")
    assert m5["e"] == "SLB" and 0.3 < m5["f"] < 1 and m5["base"]["rate"] is not None and m5["base"]["rate"] < 0.1
    assert any("so far: 1" in w for w in m5["why"])
    rs = [{"entity": "SLB", "measure": r["measure"], "origin": r["o"], "target": r["t"]} for r in rows]
    assert EM.aftershock_actuals(rs, kept) == {}  # the window is still open
    later = now + timedelta(days=8)
    kept = EM.keep_quakes(_feed([("after", now + timedelta(days=2), 5.4, -11.2, 166.0, "near Lata")], later), later)
    assert EM.aftershock_actuals([r for r in rs if r["measure"] == "m5|main"], kept) == {("SLB", m5["t"]): 1}
    assert EM.aftershock_actuals([r for r in rs if r["measure"] == "m6|main"], kept) == {("SLB", m5["t"]): 0}
    # the question reads plainly, and links to the quake on the map
    c = C.model_calls(q, "", {"SLB": "Solomon Islands"}, made=[{"family": "aftershock", "measure": m5["measure"], "entity": "SLB",
        "origin": m5["o"], "target": m5["t"], "horizon": 7, "value": m5["f"], "lo": None, "hi": None, "scale": 1,
        "bases": json.dumps(m5["base"]), "made_at": "2026-12-03T12:00:00", "why": json.dumps(m5["why"])}])[0]
    assert c["question"].startswith("Aftershock of 5 or more by ") and "M6.9 quake 52 km SSE of Lata" in c["question"]
    assert c["kind"] == "chance" and c["actual"] is True and c["result"] in ("right", "wrong") and "show=earthquakes" in c["href"]
    assert c["group"] == "aftershock:m5" and c["topic"] == "climate"


def test_aftershock_backtest_on_the_catalogue():
    con = warehouse()
    feats = []
    for i in range(30):  # 30 main shocks; every other one has an M5 aftershock three days later
        d = date(2017, 1, 1) + timedelta(days=60 * i)
        lon, lat = -170.0 + 10 * (i % 30), -20.0 + (i % 5)
        feats.append({"geometry": {"coordinates": [lon, lat]}, "properties": {"id": f"m{i}", "mag": 6.5, "date": d.isoformat()}})
        if i % 2 == 0:
            feats.append({"geometry": {"coordinates": [lon + 0.1, lat]}, "properties": {"id": f"a{i}", "mag": 5.2,
                                                                                       "date": (d + timedelta(days=3)).isoformat()}})
    con.execute("INSERT INTO layers VALUES ('earthquakes', ?)", [json.dumps({"features": feats})])
    bt = EM.aftershock_backtest(qf(con), {}, S.table)
    assert bt["n"] == 58 and {r["e"] for r in bt["countries"]} == {"M5", "M6"}
    m5 = next(r for r in bt["countries"] if r["e"] == "M5")
    assert m5["events"] == 15 and m5["skill"] > 0  # far better than the near-zero usual chance


def test_fires_kept_daily_forecast_and_settled():
    kept = {}
    start = date(2026, 10, 1)
    for i in range(70):
        d = start + timedelta(days=i)
        kept = EM.keep_fires({"AUS": 1000 + 10 * i, "NZL": 6, "BRA": 0}, d.isoformat())
    day = (start + timedelta(days=69)).isoformat()
    rows = EM.fires_now(kept, day, keys=("NZL",))
    assert {r["e"] for r in rows} == {"AUS", "NZL"}
    aus = next(r for r in rows if r["e"] == "AUS")
    assert aus["lo"] <= aus["f"] < aus["hi"] and aus["base"] == {"last": 1690} and any("Not yet a year" in w for w in aus["why"])
    bt = EM.fires_backtest({}, S.table)
    assert bt["n"] > 50 and bt["pooled"][0]["cover"] is not None
    assert EM.fires_actuals([{"entity": "AUS", "target": (start + timedelta(days=10)).isoformat()}]) == {
        ("AUS", (start + timedelta(days=10)).isoformat()): 1100}


def test_daily_reads_once_and_saves(monkeypatch):
    con = warehouse()
    q = qf(con)
    asked = []
    fires = lambda: asked.append("f") or {"countries": {"AUS": 500}}  # noqa: E731
    quakes = lambda: asked.append("q") or {"features": [], "days": 30}  # noqa: E731
    EM.daily(q, {}, fires, quakes)
    EM.daily(q, {}, fires, quakes)  # the same day: neither read again
    assert asked == ["f", "q"]
    assert EM.daily(q, {"event_forecasts_live": False}, fires, quakes) == []


def _prices(con):
    rnd = random.Random(3)
    con.execute("INSERT INTO indicators VALUES ('price_copper', 'Copper', 'US$/tonne', 0, NULL, NULL, 'M')")
    con.execute("INSERT INTO indicator_sources VALUES ('price_copper', 'wb_pinksheet', 1)")
    v, r = 5000.0, 0.0
    for i in range(240):
        r = 0.7 * r + rnd.gauss(0, 0.03)
        v *= math.exp(r)
        y, m = 2006 + i // 12, i % 12 + 1
        con.execute("INSERT INTO series VALUES ('world', 'price_copper', 'wb_pinksheet', ?, 'M', 'E', 'central', '', ?)", [date(y, m, 1), v])


def test_prices_three_months_ahead_beat_no_change_on_carrying_changes(monkeypatch):
    con = warehouse()
    _prices(con)
    q = qf(con)
    monkeypatch.setattr(EM, "date", type("D", (date,), {"today": staticmethod(lambda: date(2026, 1, 15))}))
    now = EM.price_now(q)
    assert len(now) == 1 and now[0]["t"] == "2026-03" and now[0]["lo"] < now[0]["f"] < now[0]["hi"]
    bt = EM.price_backtest(q, {}, S.table)["price_copper"]
    assert bt["n"] > 100 and bt["pooled"][0]["skill"] > 0 and bt["label"] == "Copper"
    assert EM.price_actuals(q, "price_copper")[("world", "2025-12")] > 0
    c = C.model_calls(q, "", {"world": "World"}, made=[{"family": "price", "measure": "price_copper", "entity": "world",
        "origin": now[0]["o"], "target": now[0]["t"], "horizon": 3, "value": now[0]["f"], "lo": now[0]["lo"], "hi": now[0]["hi"],
        "scale": now[0]["scale"], "bases": json.dumps(now[0]["base"]), "made_at": "2026-01-15T00:00:00", "why": "[]"}])[0]
    assert c["question"] == "Copper, March 2026" and c["usual_label"] == "no change" and c["due"] == "2026-04-11"


def test_due_dates_and_scores_for_the_new_families():
    assert C.due_for("fighting", "2027-01") == date(2027, 2, 21)
    assert C.due_for("coup", "2027-12") == date(2027, 12, 1)
    assert C.due_for("fires", "2026-12-10") == date(2026, 12, 11)
    assert C.due_for("aftershock", "2026-12-10T06:00") == date(2026, 12, 11)
    assert "fighting" in S.PARTS_DEFAULT and "coup" in S.ODDS and S.HORIZONS["price"] == (3,)


def test_fighting_months_missing_from_a_source_are_not_read_as_quiet():
    con = warehouse()
    rows = []
    for i in range(24):  # two years; UCDP's list skips one month (2025-09) everywhere
        m = date(2024 + i // 12, i % 12 + 1, 28)
        if m.strftime("%Y-%m") == "2025-09":
            rows.append(("gap", "UKR", m, "state", 1, "ucdp_candidate", 48.0, 35.0))
            continue
        for k, e in enumerate(["UKR", "SDN", "MMR", "COD"]):
            rows.append((f"u{i}{k}", e, m, "state", 1000 if e == "UKR" else 50, "ucdp_candidate", 0.0, 0.0))
    rows.append(("end", "SDN", date(2025, 12, 31), "state", 0, "ucdp_candidate", 0.0, 0.0))
    con.executemany("INSERT INTO conflict_events VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
    by, last = EM.monthly_deaths(qf(con))
    assert EM.ym(last) == "2025-12" and EM.mk("2025-09") not in by["UKR"]
    now = {r["e"]: r for r in EM.fighting_now(qf(con))}
    assert now["UKR"]["f"] == pytest.approx(1000, rel=0.05)
