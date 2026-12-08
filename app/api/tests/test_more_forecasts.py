"""More forecasts: other diseases by week, big quakes, CrisisWatch getting worse, crop health and port
traffic. Each is made again from the past, beats (or is graded against) its plain guess, and settles."""

import json
import math
import random
from datetime import date, timedelta

import duckdb
import pytest

from worldmodel_api import calls as C
from worldmodel_api import event_models as EM
from worldmodel_api import forecast_scores as S
from worldmodel_api import more_forecasts as MF

TODAY = date(2026, 12, 8)


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))


def qf(con):
    def q(sql, params=None):
        cur = con.execute(sql, params or [])
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    return q


def warehouse() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("""CREATE TABLE series (entity_id VARCHAR, indicator_id VARCHAR, source_id VARCHAR, period_start DATE, freq VARCHAR,
                   status VARCHAR, variant VARCHAR, breakdown VARCHAR, value DOUBLE)""")
    con.execute("CREATE TABLE indicator_sources (indicator_id VARCHAR, source_id VARCHAR, rank INTEGER)")
    con.execute("CREATE TABLE indicators (indicator_id VARCHAR, name VARCHAR, unit VARCHAR, decimals INTEGER)")
    return con


def first_all(bt: dict) -> dict:
    return next(p for p in bt["pooled"] if p["group"] == "all")


def test_covid_in_wastewater_follows_its_trend_and_beats_last_week():
    con = warehouse()
    rnd = random.Random(1)
    rows = []
    for e in ("NZL", "AUS", "GBR"):
        lv, step = math.log(5.0), 0.0
        d = TODAY - timedelta(days=7 * 52 * 6 + TODAY.weekday())
        while d <= TODAY - timedelta(days=7):
            step = 0.75 * step + rnd.gauss(0, 0.08)  # waves that build and fade
            lv += step - 0.02 * (lv - math.log(5.0))
            rows.append((e, "covid_wastewater", "nz_wastewater", d, "D", "E", "central", "", math.exp(lv)))
            d += timedelta(days=7)
    con.executemany("INSERT INTO series VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    con.execute("INSERT INTO indicator_sources VALUES ('covid_wastewater', 'nz_wastewater', 1)")
    q = qf(con)
    now = MF.weekly_now(q, TODAY)
    assert {(r["e"], r["h"]) for r in now} == {(e, h) for e in ("NZL", "AUS", "GBR") for h in (1, 2, 4)}
    assert all(r["lo"] <= r["f"] <= r["hi"] for r in now) and any("trend" in w for w in now[0]["why"])
    bt = MF.weekly_backtest(q, {}, S.table, TODAY)["covid_wastewater"]
    assert bt["trend_share"] > 0
    one = next(p for p in bt["pooled"] if p["group"] == "all" and p["h"] == 2)
    assert one["skill"] > 0 and 0.6 <= one["cover"] <= 0.95
    nz = next(r for r in now if r["e"] == "NZL" and r["h"] == 1)
    assert MF.weekly_actuals(q, "covid_wastewater")[("NZL", nz["o"])] == pytest.approx(nz["base"]["last"])


def quake_layer(con, quakes):
    con.execute("CREATE TABLE layers (layer_id VARCHAR, geojson VARCHAR)")
    feats = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
              "properties": {"id": f"q{i}", "mag": mag, "date": d.isoformat()}} for i, (d, mag, lon, lat) in enumerate(quakes)]
    con.execute("INSERT INTO layers VALUES ('earthquakes', ?)", [json.dumps({"type": "FeatureCollection", "features": feats})])


def test_big_quake_chance_is_higher_where_and_after_they_happen(monkeypatch):
    rnd = random.Random(5)
    quakes = []
    for lon, rate in ((10.0, 0.15), (50.0, 0.02)):  # a busy area and a quiet one
        hot = 0
        for k in range(1970 * 12, TODAY.year * 12 + TODAY.month - 1):
            if rnd.random() < (0.5 if hot else rate):
                quakes.append((date(k // 12, k % 12 + 1, 10), 6.3, lon, 0.0))
                hot = 3
            hot = max(0, hot - 1)
    con = duckdb.connect()
    quake_layer(con, quakes)
    monkeypatch.setattr(MF, "countries_near", lambda lon, lat: ["AAA"] if lon < 30 else ["BBB"])
    q = qf(con)
    now = {r["e"]: r for r in MF.quake_now(q, TODAY)}
    assert set(now) == {"AAA", "BBB"} and now["AAA"]["f"] > now["BBB"]["f"] and now["AAA"]["t"] == "2027-01"
    assert now["AAA"]["base"]["rate"] > now["BBB"]["base"]["rate"]
    bt = MF.quake_backtest(q, {}, S.table, TODAY)
    assert first_all(bt)["n"] >= 200
    got = MF.quake_actuals(q, [{"entity": "AAA", "target": "2020-01"}, {"entity": "AAA", "target": "2027-01"}])
    assert got[("AAA", "2020-01")] in (0, 1) and ("AAA", "2027-01") not in got


def test_quakes_count_near_a_country_from_its_real_outline():
    assert "NZL" in MF.countries_near(174.78, -41.29)  # Wellington
    assert "NZL" in MF.countries_near(178.9, -38.9)    # off the east coast
    assert "NZL" not in MF.countries_near(-150.0, -20.0)


def test_crisiswatch_getting_worse_is_likelier_after_it_got_worse():
    rnd = random.Random(7)
    con = duckdb.connect()
    con.execute("CREATE TABLE events (entity_id VARCHAR, kind VARCHAR, subkind VARCHAR, start_date DATE)")
    rows = []
    for i in range(30):
        bad = False
        for k in range(2008 * 12, 2026 * 12 + 11):  # to November 2026
            bad = rnd.random() < (0.45 if bad else 0.06)
            rows.append((f"C{i:02d}", "crisiswatch", "deteriorated" if bad else "unchanged", date(k // 12, k % 12 + 1, 1)))
    con.executemany("INSERT INTO events VALUES (?, ?, ?, ?)", rows)
    q = qf(con)
    now = MF.crisis_now(q, TODAY)
    assert len(now) == 30 and all(r["t"] == "2026-12" for r in now)
    worse = [r["f"] for r in now if "Deteriorated" in r["why"][0]]
    calm = [r["f"] for r in now if "Unchanged" in r["why"][0]]
    assert worse and calm and min(worse) > max(calm)
    bt = MF.crisis_backtest(q, {}, S.table, TODAY)
    assert first_all(bt)["n"] > 1000
    got = MF.crisis_actuals(q, [{"entity": "C00", "target": "2026-10"}, {"entity": "C00", "target": "2026-12"}])
    assert got[("C00", "2026-10")] in (0, 1) and ("C00", "2026-12") not in got


def crop_kept(rnd) -> dict:
    series = {}
    for crop, iso in (("wheat", "USA"), ("wheat", "AUS"), ("maize", "BRA"), ("maize", "USA"), ("wheat", "RUS")):
        rows = []
        for pid in range(4):
            v, pts = 50.0 + rnd.gauss(0, 10), []
            for w in range(60):
                v = 50 + 0.95 * (v - 50) + rnd.gauss(0, 2.5)
                d = date(2025, 10, 1) + timedelta(days=7 * w)
                y, wk, _ = d.isocalendar()
                pts.append({"year": y, "week": wk, "vci": v, "tci": v, "vhi": round(v, 1)})
            rows.append({"id": pid, "name": f"P{pid}", "series": pts})
        series[f"{crop}|{iso}"] = {"read": "2026-11-20", "rows": rows}
    return {"provinces": {}, "series": series}


def test_crop_health_drifts_back_toward_a_usual_week():
    kept = crop_kept(random.Random(9))
    now = MF.crop_now(None, date(2026, 11, 25), kept=kept)
    assert len(now) == 5 and all(r["measure"].startswith("vhi|") and 0 <= r["lo"] <= r["f"] <= r["hi"] <= 100 for r in now)
    for r in now:  # pulled toward 50 from wherever it is now
        assert abs(r["f"] - 50) < abs(r["base"]["last"] - 50) + 3
    bt = MF.crop_backtest(None, {}, S.table, kept=kept)
    assert set(bt) == {"wheat", "maize"} and first_all(bt["wheat"])["n"] > 20
    got = MF.crop_actuals("vhi|wheat", kept)
    assert ("USA", now[0]["o"]) in got


def test_port_traffic_spells_fade_back_toward_normal():
    rnd = random.Random(11)
    con = duckdb.connect()
    con.execute("""CREATE TABLE traffic_weekly (place_kind VARCHAR, place_id VARCHAR, entity_id VARCHAR, week DATE, value DOUBLE,
                   tonnes DOUBLE, normal DOUBLE, ratio DOUBLE)""")
    rows = []
    start = TODAY - timedelta(days=TODAY.weekday() + 7 * 52 * 3)
    for i in range(30):
        lr = 0.0
        for w in range(52 * 3):
            lr = 0.7 * lr + rnd.gauss(0, 0.15)
            rows.append(("port", f"port{i}", "NZL" if i < 3 else "SGP", start + timedelta(days=7 * w), 60 * math.exp(lr), None, 60.0,
                         math.exp(lr)))
    con.executemany("INSERT INTO traffic_weekly VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
    q = qf(con)
    now = MF.port_now(q, TODAY)
    assert len(now) == 30 and all(r["lo"] < r["f"] < r["hi"] for r in now)
    for r in now:
        assert abs(math.log(r["f"] / 100)) <= abs(math.log(r["base"]["last"] / 100)) + 0.05
    bt = MF.port_backtest(q, {}, S.table, TODAY)
    assert first_all(bt)["skill"] > 0
    got = MF.port_actuals(q, now[0]["measure"])
    assert got[(now[0]["e"], now[0]["o"])] == pytest.approx(now[0]["base"]["last"], rel=0.01)


def test_more_families_are_wired_into_the_forecast_log():
    assert set(MF.FAMILIES) <= set(EM.FAMILIES) and {"quake", "crisis"} <= S.ODDS and S.HORIZONS["weekly"] == (1, 2, 4)
    assert C.due_for("quake", "2027-01") == date(2027, 2, 2) and C.due_for("crisis", "2026-12") == date(2027, 1, 8)
    assert C.due_for("port", "2026-12-14") == date(2026, 12, 28)
    assert MF.question("crisis", "", "Sudan", "2027-01", {}) == "CrisisWatch rates Sudan Deteriorated for January 2027"
    assert MF.question("port", "", "Singapore", "2026-12-14", {"port": "Singapore"}).startswith("Ship calls at Singapore")
    assert C._href("weekly", "covid_wastewater", "NZL") == "/disease?country=NZL&measure=covid_wastewater"
