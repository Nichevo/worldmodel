"""Economy now and the World grid on a small made-up warehouse."""

from datetime import date

import duckdb
import pytest

from worldmodel_api import economy

TODAY = date(2026, 12, 8)


@pytest.fixture(scope="module")
def q():
    con = duckdb.connect()
    con.execute("""CREATE TABLE series (entity_id VARCHAR, indicator_id VARCHAR, period_start DATE, freq VARCHAR, breakdown VARCHAR,
                   variant VARCHAR, source_id VARCHAR, value DOUBLE, status VARCHAR)""")
    con.execute("CREATE TABLE indicator_sources (indicator_id VARCHAR, source_id VARCHAR, rank INTEGER)")
    con.execute("CREATE TABLE indicators (indicator_id VARCHAR, name VARCHAR, unit VARCHAR, decimals INTEGER, frequency VARCHAR)")
    con.execute("CREATE TABLE sources (source_id VARCHAR, name VARCHAR, short_name VARCHAR)")
    con.execute("CREATE TABLE entities (entity_id VARCHAR, name VARCHAR, short_name VARCHAR, type VARCHAR, valid_to DATE)")
    con.execute("CREATE TABLE memberships (group_id VARCHAR, member_id VARCHAR, valid_from DATE, valid_to DATE)")
    for i, s, r in [("m_cpi_yoy", "oecd_kei", 1), ("m_cpi_yoy", "wb_gem", 2), ("inflation", "imf_weo", 1),
                    ("m_unemployment", "oecd_kei", 1), ("unemployment", "world_bank_wdi", 1), ("bis_policy_rate_m", "bis", 1)]:
        con.execute("INSERT INTO indicator_sources VALUES (?, ?, ?)", [i, s, r])
    for i, n, u, f in [("m_cpi_yoy", "Inflation, monthly", "%", "M"), ("inflation", "Inflation", "%", "A"),
                       ("m_unemployment", "Unemployment, monthly", "%", "M"), ("unemployment", "Unemployment", "%", "A"),
                       ("bis_policy_rate_m", "Policy rate", "%", "M")]:
        con.execute("INSERT INTO indicators VALUES (?, ?, ?, 1, ?)", [i, n, u, f])
    con.execute("INSERT INTO sources VALUES ('oecd_kei', 'OECD', 'OECD short-term'), ('wb_gem', 'World Bank', 'World Bank GEM')")
    for e in ("NZL", "FJI", "USA", "FRA"):
        con.execute("INSERT INTO entities VALUES (?, ?, NULL, 'country', NULL)", [e, e])
    con.execute("INSERT INTO memberships VALUES ('oecd', 'NZL', NULL, NULL), ('oecd', 'USA', NULL, NULL)")

    def add(e, i, src, d, v, f="M"):
        con.execute("INSERT INTO series VALUES (?, ?, ?, ?, '', 'central', ?, ?, 'E')", [e, i, d, f, src, v])
    for m, v in [(1, 3.0), (10, 2.9), (11, 2.7)]:
        add("USA", "m_cpi_yoy", "oecd_kei", date(2026, m, 1), v)
    add("USA", "m_cpi_yoy", "oecd_kei", date(2025, 11, 1), 2.6)
    add("USA", "m_cpi_yoy", "wb_gem", date(2026, 11, 1), 9.9)  # second source: not used where the first has the country
    add("FJI", "m_cpi_yoy", "wb_gem", date(2026, 9, 1), 3.1)  # only the second source has Fiji
    add("FRA", "m_cpi_yoy", "oecd_kei", date(2025, 12, 1), 0.8)  # the first source stopped a year ago
    add("FRA", "m_cpi_yoy", "wb_gem", date(2026, 10, 1), 3.7)
    add("FRA", "m_cpi_yoy", "wb_gem", date(2026, 11, 1), 3.1)
    add("NZL", "m_cpi_yoy", "oecd_kei", date(2026, 7, 1), 3.0, "Q")
    add("NZL", "m_cpi_yoy", "oecd_kei", date(2026, 4, 1), 2.5, "Q")
    add("NZL", "m_unemployment", "oecd_kei", date(2021, 1, 1), 4.0)  # too old: the yearly figure is newer
    add("NZL", "unemployment", "world_bank_wdi", date(2025, 1, 1), 5.0, "A")
    add("NZL", "bis_policy_rate_m", "bis", date(2026, 11, 1), 2.25)
    add("NZL", "bis_policy_rate_m", "bis", date(2026, 10, 1), 2.5)

    def run(sql, params=None):
        cur = con.execute(sql, params or [])
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    return run


def fig(card, fid):
    return next(f for g in card["groups"] for f in g["figures"] if f["id"] == fid)


def test_now_picks_monthly_then_yearly(q):
    card = economy.now(q, "NZL", TODAY)
    cpi = fig(card, "cpi")
    assert cpi["latest"] == {"period": "2026-Q3", "value": 3.0} and cpi["freq"] == "Q"
    assert cpi["previous"]["period"] == "2026-Q2" and cpi["change"] == 0.5
    unemp = fig(card, "unemp")
    assert unemp["indicator_id"] == "unemployment" and unemp["latest"]["period"] == "2025"
    rate = fig(card, "rate")
    assert rate["change"] == -0.25 and rate["spark"][-1] == ["2026-11", 2.25]
    assert {m["id"] for m in card["missing"]} >= {"bci", "tb"}


def test_now_sources_and_year_ago(q):
    us = fig(economy.now(q, "USA", TODAY), "cpi")
    assert us["source_id"] == "oecd_kei" and us["source"] == "OECD short-term" and us["latest"]["value"] == 2.7
    assert us["year_ago"] == {"period": "2025-11", "value": 2.6} and us["change_year"] == pytest.approx(0.1)
    fj = fig(economy.now(q, "FJI", TODAY), "cpi")
    assert fj["source_id"] == "wb_gem" and fj["latest"]["period"] == "2026-09"
    fr = fig(economy.now(q, "FRA", TODAY), "cpi")  # the first source stopped well behind: the newer one is shown
    assert fr["source_id"] == "wb_gem" and fr["latest"]["period"] == "2026-11"


def test_next_release():
    nxt = economy.next_releases(date(2026, 11, 1))
    assert ("USA", "unemployment") in nxt and nxt[("USA", "unemployment")]["date"] >= "2026-11-01"


def test_grid(q):
    g = economy.grid(q, ids=["NZL", "USA", "FJI"], cols=["cpi", "rate"], today=TODAY)
    assert [c["id"] for c in g["columns"]] == ["cpi", "rate"]
    by = {r["entity_id"]: r["cells"] for r in g["rows"]}
    assert by["FJI"]["cpi"]["value"] == 3.1 and "rate" not in by["FJI"]
    assert by["NZL"]["rate"]["period"] == "2026-11"
    assert economy.set_members(q, {"group": "oecd"}) == ["NZL", "USA"] or set(economy.set_members(q, {"group": "oecd"})) == {"NZL", "USA"}
    assert "G20 and key" in g["sets"]
