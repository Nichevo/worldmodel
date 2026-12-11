"""NZ nowcasts: visitor arrivals from international flights landing, and sea trade from port tonnes; each made
again from the past and checked against the simple guess, and saved for the running record."""

import math
import random
from datetime import date

import duckdb
import pytest

from worldmodel_api import forecast_scores as S
from worldmodel_api import more_forecasts as MF
from worldmodel_api import nz_nowcasts as NZ

TODAY = date(2026, 12, 10)


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))


def months(a: date, b: date):
    m = a
    while m <= b:
        yield m
        m = NZ.add_months(m, 1)


def warehouse(visitors_to=date(2026, 10, 1), trade_to=date(2026, 9, 1)):
    rnd = random.Random(7)
    con = duckdb.connect()
    con.execute("""CREATE TABLE series (entity_id VARCHAR, indicator_id VARCHAR, period_start DATE, freq VARCHAR,
                   breakdown VARCHAR, variant VARCHAR, value DOUBLE)""")
    con.execute("""CREATE TABLE port_goods (entity_id VARCHAR, period DATE, freq VARCHAR, direction VARCHAR, kind VARCHAR,
                   partner_id VARCHAR, value DOUBLE)""")
    con.execute("CREATE TABLE traffic_weekly (place_kind VARCHAR, place_id VARCHAR, entity_id VARCHAR, week DATE, tonnes DOUBLE)")
    flights, level, tons = {}, 1.0, {}
    for m in months(date(2019, 1, 1), date(2026, 12, 1)):
        season = 1 + 0.35 * math.cos((m.month - 1) / 12 * 2 * math.pi)
        level *= math.exp(rnd.gauss(0.004, 0.03))
        f = 2000 * season * level
        flights[m] = f
        if m <= visitors_to:
            con.execute("INSERT INTO series VALUES ('NZL', 'nz_visitor_arrivals_m', ?, 'M', '', 'central', ?)",
                        [m, f * 150 * math.exp(rnd.gauss(0, 0.02))])
        t = 1e6 * (1 + 0.1 * math.sin(m.month)) * math.exp(rnd.gauss(0, 0.06)) * (1 + 0.003 * (m.year - 2019) * 12)
        tons[m] = t
        for w in range(4):
            con.execute("INSERT INTO traffic_weekly VALUES ('port', 'p1', 'NZL', ?, ?)", [date(m.year, m.month, 1 + 7 * w), t])
        if m <= trade_to:
            for d, k in (("out", 5e3), ("in", 4.5e3)):
                con.execute("INSERT INTO port_goods VALUES ('NZL', ?, 'M', ?, 'sea', '', ?)", [m, d, k * t * math.exp(rnd.gauss(0, 0.02))])
                con.execute("INSERT INTO port_goods VALUES ('NZL', ?, 'M', ?, 'sea', 'AUS', 1e12)", [m, d])  # by partner: not added

    def q(sql, params=None):
        cur = con.execute(sql, params or [])
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    days = {}
    for m, f in flights.items():
        for d in range(1, NZ.days_in(m) + 1):
            if date(m.year, m.month, d) < TODAY:
                days[date(m.year, m.month, d).isoformat()] = f / NZ.days_in(m)
    return q, days


def test_trade_nowcast_beats_the_simple_guess_and_skips_partner_rows(monkeypatch):
    q, days = warehouse()
    monkeypatch.setattr(NZ, "landings", lambda q: days)
    a = NZ.published(q, "nz_exports_sea")
    assert a[date(2026, 9, 1)] < 1e11  # partner rows are not added in
    bt = MF.backtest(q, "nzcast", {}, S.table)
    ex = bt["nz_exports_sea"]["pooled"][0]
    assert ex["n"] > 20 and ex["skill"] > 0.3
    vis = bt["nz_visitors"]["pooled"][0]
    assert vis["skill"] > 0.3 and 0.6 <= vis["cover"] <= 1


def test_now_rows_cover_the_unpublished_months(monkeypatch):
    q, days = warehouse()
    monkeypatch.setattr(NZ, "landings", lambda q: days)
    rows = NZ.now_rows(q, TODAY)
    got = {(r["measure"], r["t"]) for r in rows}
    assert ("nz_visitors", "2026-11") in got
    assert ("nz_visitors", "2026-12") not in got  # only 9 of 31 days counted so far: too few
    assert ("nz_exports_sea", "2026-10") in got and ("nz_imports_sea", "2026-12") in got
    v = next(r for r in rows if r["t"] == "2026-11" and r["measure"] == "nz_visitors")
    assert v["lo"] < v["f"] < v["hi"] and v["h"] == 1 and v["base"]["usual"] > 0
    assert "flights now / then" in v["why"][0]
    assert MF.question("nzcast", "Overseas visitor arrivals to New Zealand", "New Zealand", "2026-11", {}).startswith(
        "Overseas visitor arrivals to New Zealand, November 2026")


def test_visitors_without_a_year_of_flights_use_arrivals_per_flight(monkeypatch):
    q, days = warehouse()
    recent = {d: n for d, n in days.items() if d >= "2026-06-01"}
    a = NZ.published(q, "nz_visitors")
    fl = NZ.landings_monthly(recent)
    got = NZ.visitors_call(a, fl, date(2026, 11, 1), date(2026, 10, 1))
    assert got and "per flight" in got[1]
    assert abs(got[0] / (fl[date(2026, 11, 1)][0] * 150) - 1) < 0.1


def test_counting_international_landings():
    country = {"NZAA": "NZ", "NZCH": "NZ", "YSSY": "AU", "KLAX": "US"}.get
    rows = [["a", "c", "YSSY", "NZAA", 0, 0], ["b", "c", "NZCH", "NZAA", 0, 0], ["c", "c", "NZAA", "YSSY", 0, 0],
            ["d", "c", "KLAX", "NZCH", 0, 0], ["e", "c", None, "NZAA", 0, 0], ["f", "c", "XXXX", "NZAA", 0, 0]]
    assert NZ.count_intl_landings(rows, country) == 2


def test_overview_explains_what_is_missing():
    con = duckdb.connect()

    def q(sql, params=None):
        raise duckdb.CatalogException("no table")
    got = NZ.overview(q)
    assert [m["measure"] for m in got["measures"]] == ["nz_visitors", "nz_exports_sea", "nz_imports_sea"]
    assert "STATSNZ_API_KEY" in got["measures"][0]["missing"]
