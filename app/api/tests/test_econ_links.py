"""Markets, Currencies, commodity links, calendar figures and figure alerts on a small made-up warehouse."""

import math
import random
from datetime import date, timedelta

import duckdb
import pytest

from worldmodel_api import econ_links

TODAY = date(2026, 12, 8)


def weakness(k: int) -> float:
    """The US dollar in the made-up world: every currency and gold rise when it falls."""
    return 1 + 0.2 * math.sin(k / 4)


def nzd(k: int) -> float:
    return (1.6 + 0.001 * ((k * 5) % 7)) / weakness(k)


@pytest.fixture(scope="module")
def q():
    con = duckdb.connect()
    con.execute("""CREATE TABLE series (entity_id VARCHAR, indicator_id VARCHAR, period_start DATE, freq VARCHAR, breakdown VARCHAR,
                   variant VARCHAR, source_id VARCHAR, value DOUBLE, status VARCHAR)""")
    con.execute("CREATE TABLE indicator_sources (indicator_id VARCHAR, source_id VARCHAR, rank INTEGER)")
    con.execute("CREATE TABLE indicators (indicator_id VARCHAR, name VARCHAR, unit VARCHAR, decimals INTEGER, frequency VARCHAR)")
    con.execute("CREATE TABLE sources (source_id VARCHAR, name VARCHAR, short_name VARCHAR)")
    con.execute("CREATE TABLE entities (entity_id VARCHAR, name VARCHAR, short_name VARCHAR, type VARCHAR, valid_to DATE)")
    for i, s in [("sx_iron_ore", "baci"), ("sx_gold", "baci"), ("anz_all", "anz_cpi"), ("anz_all_nzd", "anz_cpi"), ("anz_dairy", "anz_cpi"),
                 ("anz_meat", "anz_cpi"), ("fx_usd_d", "ecb_fx"), ("mk_bond_10y_d", "fred_markets"), ("m_bond_10y", "oecd_kei"),
                 ("price_iron_ore", "wb_pinksheet"), ("price_gold", "wb_pinksheet"), ("bis_eer_real_m", "bis"),
                 ("bis_policy_rate_m", "bis"), ("m_cpi_yoy", "oecd_kei"), ("gdp_growth_q", "oecd")]:
        con.execute("INSERT INTO indicator_sources VALUES (?, ?, 1)", [i, s])
    for i, u, f in [("fx_usd_d", "local currency per US$", "D"), ("mk_bond_10y_d", "%", "D"), ("m_bond_10y", "%", "M"),
                    ("price_iron_ore", "$/dmtu", "M"), ("m_cpi_yoy", "%", "M"), ("bis_policy_rate_m", "%", "M")]:
        con.execute("INSERT INTO indicators VALUES (?, ?, ?, 2, ?)", [i, i, u, f])
    con.execute("INSERT INTO sources VALUES ('fred_markets', 'FRED', 'FRED markets')")
    for e in ("NZL", "AUS", "USA", "JPN", "CAN", "CHE", "GBR", "CHN", "world"):
        con.execute("INSERT INTO entities VALUES (?, ?, NULL, ?, NULL)", [e, e, "world" if e == "world" else "country"])

    def add(e, i, src, d, v, f="M"):
        con.execute("INSERT INTO series VALUES (?, ?, ?, ?, '', 'central', ?, ?, 'E')", [e, i, d, f, src, v])
    # five years of months: iron ore swings and the Australian dollar follows it; the other currencies and gold
    # go only where the US dollar goes, down and up again
    rnd = random.Random(4)
    for k in range(62):
        m = date(2021 + (k + 10) // 12, (k + 10) % 12 + 1, 1)
        ore = 100 + 30 * math.sin(k / 3)
        weak = weakness(k)
        add("world", "price_iron_ore", "wb_pinksheet", m, ore)
        add("world", "price_gold", "wb_pinksheet", m, 1800 * weak * (1 + rnd.gauss(0, 0.03)))
        for i, v in (("anz_all", 200 + k), ("anz_all_nzd", 300 + k), ("anz_dairy", 250 + 2 * k), ("anz_meat", 150 - k / 2)):
            add("NZL", i, "anz_cpi", m, v)
        own = [rnd.gauss(0, 0.005) for _ in range(5)]
        for day in (m, m + timedelta(days=14)):
            add("AUS", "fx_usd_d", "ecb_fx", day, 1 / (0.5 + ore / 400) / weak, "D")
            add("NZL", "fx_usd_d", "ecb_fx", day, nzd(k), "D")
            for x, (e, r) in zip(own, (("JPN", 150), ("CAN", 1.35), ("CHE", 0.9), ("GBR", 0.75), ("CHN", 7))):
                add(e, "fx_usd_d", "ecb_fx", day, r / weak * (1 + x), "D")
            add("USA", "fx_usd_d", "ecb_fx", day, 1.0, "D")
        add("AUS", "bis_eer_real_m", "bis", m, 110.0 if k == 61 else 100.0)
    add("NZL", "bis_policy_rate_m", "bis", date(2026, 11, 1), 2.25)
    add("AUS", "bis_policy_rate_m", "bis", date(2026, 11, 1), 3.6)
    for d, v in [(date(2025, 12, 1), 4.0), (date(2026, 11, 3), 4.2), (date(2026, 11, 26), 4.1), (date(2026, 12, 3), 4.15)]:
        add("USA", "mk_bond_10y_d", "fred_markets", d, v, "D")
    add("NZL", "m_bond_10y", "oecd_kei", date(2026, 10, 1), 4.3)
    add("NZL", "m_bond_10y", "oecd_kei", date(2026, 11, 1), 4.4)
    for m, v in [(7, 2.0), (8, 2.2), (9, 2.4), (10, 2.6), (11, 2.7)]:
        add("USA", "m_cpi_yoy", "oecd_kei", date(2026, m, 1), v)
    # trade in 2024: Australia sells iron ore, Canada and Switzerland gold, and New Zealand milk, meat and a little gold
    for e, i, v in [("AUS", "sx_iron_ore", 80.0), ("AUS", "sx_gold", 1.0), ("CAN", "sx_gold", 40.0), ("CHE", "sx_gold", 90.0),
                    ("JPN", "sx_iron_ore", 0.5), ("NZL", "sx_gold", 2.0), ("AUS", "tgx_26", 200.0), ("CAN", "tgx_71", 400.0),
                    ("CHE", "tgx_71", 300.0), ("JPN", "tgx_87", 700.0), ("NZL", "tgx_04", 60.0), ("NZL", "tgx_35", 10.0),
                    ("NZL", "tgx_02", 30.0), ("NZL", "tgx_71", 100.0), ("NZL", "sm_iron_ore", 4.0), ("NZL", "tgm_26", 100.0)]:
        add(e, i, "baci", date(2024, 1, 1), v, "A")

    def run(sql, params=None):
        cur = con.execute(sql, params or [])
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    return run


def test_markets_daily_first_then_monthly(q):
    got = econ_links.markets(q, TODAY)
    bonds = next(g for g in got["groups"] if g["name"] == "10-year bond yields")
    us = next(r for r in bonds["rows"] if r["entity_id"] == "USA")
    assert us["indicator_id"] == "mk_bond_10y_d" and us["value"] == 4.15 and us["source"] == "FRED markets"
    assert us["week"] == pytest.approx(0.05) and us["year"] == pytest.approx(0.15)
    nz = next(r for r in bonds["rows"] if r["entity_id"] == "NZL")
    assert nz["freq"] == "M" and nz["week"] is None and nz["month"] == pytest.approx(0.1) and nz["period"] == "2026-11"
    cur = next(g for g in got["groups"] if g["name"] == "Currencies")
    nzd = next(r for r in cur["rows"] if r["entity_id"] == "NZL")
    assert nzd["value"] < 1  # US dollars per NZ dollar


def test_currencies_priced_in_base_with_tie(q):
    got = econ_links.currencies(q, "NZD", TODAY)
    assert got["base"] == "NZD"
    aud = next(r for r in got["rows"] if r["currency"] == "AUD")
    usd = next(r for r in got["rows"] if r["currency"] == "USD")
    assert usd["value"] == pytest.approx(nzd(61))  # NZ dollars per US dollar
    assert aud["tie"] and aud["tie"]["price_id"] == "price_iron_ore" and aud["tie"]["r"] > 0.9
    # the Canadian dollar and the franc rise with gold, which their countries sell, but only because the US dollar
    # falls; the yen's country hardly sells either
    assert {r["currency"]: r["tie"] for r in got["rows"] if r["currency"] in ("CAD", "CHF", "JPY")} == {"CAD": None, "CHF": None, "JPY": None}
    assert aud["rate_gap"] == pytest.approx(1.35)
    assert aud["cheap_dear"] > 0 and aud["twi"]["value"] == 110.0
    assert not any(r["currency"] == "NZD" for r in got["rows"])
    assert econ_links.currencies(q, "XXX", TODAY)["base"] == "USD"


def test_the_dollars_own_moves_are_taken_out():
    months = [date(2021 + k // 12, k % 12 + 1, 1) for k in range(61)]
    dollar = {m: weakness(k) for k, m in enumerate(months)}
    rnd = random.Random(4)
    gold = {m: 1800 * dollar[m] * (1 + rnd.gauss(0, 0.03)) for m in months}
    franc = {m: dollar[m] * (1 + rnd.gauss(0, 0.005)) for m in months}
    assert econ_links._corr(franc, gold, 60)[0] > 0.5
    assert abs(econ_links._apart_from(franc, gold, dollar, 60)[0]) < 0.25
    assert econ_links._apart_from(franc, gold, {}, 60) == econ_links._corr(franc, gold, 60)  # too few currencies to tell


def test_period_words():
    assert econ_links.period_of("October 2026") == "2026-10"
    assert econ_links.period_of("2026 Q3") == "2026-Q3"
    assert econ_links.period_of("September 2026 quarter") == "2026-Q3"
    assert econ_links.period_of("") is None


def test_forecast_damped_trend_and_hold():
    assert econ_links.forecast([1.0, 2.0, 3.0, 4.0]) == pytest.approx(4.5)
    assert econ_links.forecast([2.0, 2.25, 2.5, 2.5], hold=True) == 2.5


def test_calendar_values(q):
    items = [{"country": "USA", "indicator": "inflation", "period": "November 2026", "date": "2026-12-10"},
             {"country": "USA", "indicator": "inflation", "period": "December 2026", "date": "2027-01-13"},
             {"country": "NZL", "indicator": "bis_policy_rate_m", "period": "February 2027", "date": "2027-02-18"}]
    econ_links.calendar_values(q, items, TODAY)
    out, ahead, rate = (i["figure"] for i in items)
    assert out["actual"] == {"period": "2026-11", "value": 2.7} and out["before"]["value"] == 2.6
    assert out["forecast"]["value"] == pytest.approx(2.6 + 0.5 * 0.2) and out["surprise"] == pytest.approx(-0.0)
    assert ahead["actual"] is None and ahead["before"]["period"] == "2026-11"
    assert rate["forecast"] == {"value": 2.25, "how": "no change assumed"}


def test_alerts(q, tmp_path, monkeypatch):
    monkeypatch.setattr(econ_links.local, "user_dir", lambda: tmp_path)
    econ_links.set_alert("USA", "cpi", True, "2026-10")
    news = econ_links.alert_news(q, TODAY)
    assert len(news) == 1 and news[0]["period"] == "2026-11" and news[0]["previous"] == 2.6
    assert econ_links.alert_news(q, TODAY)  # still news this week
    econ_links.set_alert("USA", "cpi", False)
    assert econ_links.alerts() == []


def test_links_export_index_and_tie(q, monkeypatch):
    stages = {"iron_ore": {"stage": "iron_ore", "stage_name": "Iron ore", "year": 2024, "x": {"AUS": 80.0}, "m": {"NZL": 5.0}},
              "gold": {"stage": "gold", "stage_name": "Gold", "year": 2024, "x": {"AUS": 20.0}, "m": {}}}
    monkeypatch.setattr(econ_links, "_price_stages", lambda q, key: stages)
    monkeypatch.setattr(econ_links, "_goods_total", lambda q, e, p, y: 200.0)
    got = econ_links.links(q, "AUS", "k", TODAY)
    ex = got["exports"]
    assert ex["usd"][0][1] == 100 and len(ex["usd"]) == econ_links.INDEX_MONTHS and ex["source"] is None
    assert [b["share"] for b in ex["basket"]] == [80.0, 20.0] and ex["covers"] == 50.0
    assert ex["local"] and got["imports"]["usd"] == [] and got["terms"] == []
    assert got["tie"]["price_id"] == "price_iron_ore" and len(got["tie"]["currency_line"]) == econ_links.INDEX_MONTHS


def test_new_zealand_exports_are_priced_by_anz(q):
    got = econ_links.links(q, "NZL", "build", TODAY)
    ex = got["exports"]
    assert ex["source"] == "ANZ Commodity Price Index" and ex["year"] == 2024
    assert [(b["name"], b["price_id"], b["share"]) for b in ex["basket"]] == [("Dairy", "anz_dairy", 70.0), ("Meat and wool", "anz_meat", 30.0)]
    assert ex["covers"] == 50.0 and len(ex["usd"]) == econ_links.INDEX_MONTHS and ex["usd"][0][1] == 100
    assert ex["usd"][-1][1] == pytest.approx(100 * 261 / 202, abs=0.01) and ex["local"][-1][1] == pytest.approx(100 * 361 / 302, abs=0.01)
    # iron ore is 4% of what it buys: too little for an import price index, so no terms of trade either
    assert got["imports"]["covers"] == 4.0 and got["imports"]["usd"] == [] and got["terms"] == []
    assert got["imports"]["basket"][0]["price_id"] == "price_iron_ore"


def test_price_stages_read_in_one_go(q):
    asked = []
    econ_links._price_stages(lambda *a: asked.append(a) or q(*a), "once")
    got = econ_links._price_stages(lambda *a: asked.append(a) or q(*a), "once")
    assert len(asked) == 1 and got["iron_ore"]["x"] == {"AUS": 80.0, "JPN": 0.5} and got["iron_ore"]["m"] == {"NZL": 4.0}
    assert got["gold"]["year"] == 2024
