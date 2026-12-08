"""Forecasts of monthly figures, central bank moves, market ranges and gas storage: made again from the past,
saved with reasons, settled when the figure comes in, and graded fairly."""

import math
import random
from datetime import date, timedelta

import duckdb
import pytest

from worldmodel_api import calls as C
from worldmodel_api import econ_forecasts as EF
from worldmodel_api import event_models as EM
from worldmodel_api import forecast_scores as S

TODAY = date(2026, 12, 1)


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    C._cache.clear()


def warehouse() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("""CREATE TABLE series (entity_id VARCHAR, indicator_id VARCHAR, source_id VARCHAR, period_start DATE, freq VARCHAR,
                   status VARCHAR, variant VARCHAR, breakdown VARCHAR, value DOUBLE)""")
    con.execute("CREATE TABLE indicator_sources (indicator_id VARCHAR, source_id VARCHAR, rank INTEGER)")
    con.execute("CREATE TABLE indicators (indicator_id VARCHAR, name VARCHAR, unit VARCHAR, decimals INTEGER)")
    return con


def put(con, ind: str, e: str, pts, freq: str = "M", src: str = "src"):
    con.executemany("INSERT INTO series VALUES (?, ?, ?, ?, ?, 'E', 'central', '', ?)", [(e, ind, src, d, freq, v) for d, v in pts])
    if not con.execute("SELECT 1 FROM indicator_sources WHERE indicator_id = ?", [ind]).fetchall():
        con.execute("INSERT INTO indicator_sources VALUES (?, ?, 1)", [ind, src])
        con.execute("INSERT INTO indicators VALUES (?, ?, '%', 1)", [ind, ind.replace("_", " ")])


def qf(con):
    def q(sql, params=None):
        cur = con.execute(sql, params or [])
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    return q


def months(n: int, end: date = date(2026, 10, 1)):
    k0 = end.year * 12 + end.month - 1 - n + 1
    return [date((k0 + i) // 12, (k0 + i) % 12 + 1, 1) for i in range(n)]


def test_monthly_figures_follow_their_trend_and_beat_no_change():
    con = warehouse()
    rnd = random.Random(2)
    for e in ("NZL", "AUS", "GBR", "USA"):
        v, step, pts = 3.0, 0.0, []
        for d in months(14 * 12):
            step = 0.8 * step + rnd.gauss(0, 0.15)  # changes that carry on
            v += step
            pts.append((d, v))
        put(con, "m_cpi_yoy", e, pts)
    q = qf(con)
    now = EF.monthly_now(q, TODAY)
    assert {r["e"] for r in now} == {"NZL", "AUS", "GBR", "USA"} and all(r["t"] == "2026-11" for r in now)
    assert all(r["lo"] < r["f"] < r["hi"] for r in now) and any("trend" in w for w in now[0]["why"])
    bt = EF.monthly_backtest(q, {}, S.table, TODAY)["m_cpi_yoy"]
    one = next(p for p in bt["pooled"] if p["group"] == "all")
    assert bt["share"] > 0 and one["skill"] > 0 and 0.6 <= one["cover"] <= 0.95
    nz = next(r for r in now if r["e"] == "NZL")
    assert EF.monthly_actuals(q, "m_cpi_yoy")[("NZL", "2026-10")] == pytest.approx(nz["base"]["naive"])


def test_central_bank_cuts_are_likelier_after_cuts_and_settle_on_the_rate():
    con = warehouse()
    rnd = random.Random(3)
    for i in range(12):
        e, r, pts, infl = f"C{i:02d}", 4.0, [], []
        for d in months(27 * 12):
            if rnd.random() < 0.15:  # moves come in runs in one direction, set by inflation against 2%
                r = max(0.0, r + (0.25 if (r - 4) < rnd.gauss(0, 1.5) else -0.25))
            pts.append((d, r))
            infl.append((d, 2 + (r - 3.5) + rnd.gauss(0, 0.3)))
        put(con, "bis_policy_rate_m", e, pts)
        put(con, "m_cpi_yoy", e, infl)
    q = qf(con)
    now = EF.policy_now(q, TODAY)
    kinds = {r["measure"] for r in now}
    assert kinds == {"cut_3m", "hike_3m"} and all(0 < r["f"] < 1 for r in now) and now[0]["t"] == "2027-01"
    bt = EF.policy_backtest(q, {}, S.table, TODAY)
    assert set(bt) <= {"cut", "hike"} and bt and all(next(iter(v["pooled"]))["n"] > 100 for v in bt.values())
    # settled from the rate three months on
    rows = [{"entity": "C00", "measure": "cut_3m", "origin": "2026-06", "target": "2026-09"}]
    got = EF.policy_actuals(q, rows)
    assert got.get(("C00", "2026-09")) in (0, 1)


def test_market_ranges_hold_about_eight_in_ten_and_are_graded_on_that():
    con = warehouse()
    rnd = random.Random(4)
    v, pts, d = 1.6, [], TODAY - timedelta(days=8 * 365)
    while d <= TODAY - timedelta(days=1):
        if d.weekday() < 5:
            v *= math.exp(rnd.gauss(0, 0.006))
            pts.append((d, v))
        d += timedelta(days=1)
    put(con, "fx_usd_d", "NZL", pts, freq="D")
    q = qf(con)
    now = [r for r in EF.market_now(q, TODAY) if r["e"] == "NZL"]
    assert len(now) == 1 and now[0]["f"] == pytest.approx(1 / pts[-1][1]) and now[0]["lo"] < now[0]["f"] < now[0]["hi"]
    bt = EF.market_backtest(q, {}, S.table, TODAY)
    one = next(p for t in bt.values() for p in t["pooled"] if p["group"] == "all")
    assert 0.65 <= one["cover"] <= 0.95
    assert C.range_skill(0.8) == pytest.approx(0.2) and C.range_skill(0.6) < 0 < C.range_skill(0.75)


def test_gas_storage_follows_the_usual_season():
    con = warehouse()
    pts, d = [], date(2019, 1, 1)
    while d <= TODAY - timedelta(days=2):
        doy = d.timetuple().tm_yday
        pts.append((d, 55 + 40 * math.sin(2 * math.pi * (doy - 120) / 365)))
        d += timedelta(days=1)
    put(con, "gas_storage_fill", "DEU", pts, freq="D")
    q = qf(con)
    now = EF.storage_now(q, TODAY)
    assert len(now) == 1 and now[0]["f"] < pts[-1][1]  # December: storage is drawn down
    bt = EF.storage_backtest(q, {}, S.table, TODAY)
    one = next(p for p in bt["pooled"] if p["group"] == "all")
    assert one["skill"] > 0 and one["n"] > 50


def test_new_families_are_wired_into_the_forecast_log():
    assert set(EF.FAMILIES) <= set(EM.FAMILIES) and "policy" in S.ODDS and S.HORIZONS["market"] == (30,)
    assert C.due_for("monthly", "2026-11") == date(2026, 12, 1) + timedelta(days=42)
    assert C.due_for("market", "2026-12-31") == date(2027, 1, 1)
    assert EF.question("policy", "Central bank cuts its rate within 3 months (chance)", "New Zealand", "2027-02", {}) \
        == "New Zealand's central bank cuts its rate by end of February 2027"
