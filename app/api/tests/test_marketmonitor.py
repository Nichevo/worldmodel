"""The market symbol call (marketmonitor.py) and the calendar's stable forecast fields, on a small made-up warehouse."""

import math
from datetime import date, timedelta

import duckdb
import pytest

from worldmodel_api import econ_links, marketmonitor as mm

TODAY = date(2026, 12, 21)


def walk(start: float, days: int, step: float, end: date) -> list[tuple[date, float]]:
    """A made-up daily price: weekdays only, swinging up and down."""
    out, v, d = [], start, end - timedelta(days=days)
    i = 0
    while d <= end:
        if d.weekday() < 5:
            v *= math.exp(step * math.sin(i / 7.0))
            out.append((d, v))
            i += 1
        d += timedelta(days=1)
    return out


@pytest.fixture(scope="module")
def q():
    con = duckdb.connect()
    con.execute("""CREATE TABLE series (entity_id VARCHAR, indicator_id VARCHAR, period_start DATE, freq VARCHAR, breakdown VARCHAR,
                   variant VARCHAR, source_id VARCHAR, value DOUBLE, status VARCHAR)""")
    con.execute("CREATE TABLE indicator_sources (indicator_id VARCHAR, source_id VARCHAR, rank INTEGER)")
    con.execute("CREATE TABLE indicators (indicator_id VARCHAR, name VARCHAR, unit VARCHAR, decimals INTEGER, frequency VARCHAR)")
    con.execute("CREATE TABLE sources (source_id VARCHAR, name VARCHAR, short_name VARCHAR)")
    for i, s in [("fx_usd_d", "ecb_fx"), ("mk_sp500", "fred_markets"), ("bis_policy_rate_m", "bis"), ("rbnz_ocr_d", "rbnz"),
                 ("m_cpi_yoy", "oecd_kei"), ("price_gold", "wb_pinksheet")]:
        con.execute("INSERT INTO indicator_sources VALUES (?, ?, 1)", [i, s])
        con.execute("INSERT INTO indicators VALUES (?, ?, '%', 2, 'M')", [i, i])
    con.execute("INSERT INTO sources VALUES ('ecb_fx', 'ECB', 'ECB reference rates')")

    def add(e, i, src, d, v, f):
        con.execute("INSERT INTO series VALUES (?, ?, ?, ?, '', 'central', ?, ?, 'E')", [e, i, d, f, src, v])
    for d, v in walk(1.6, 3 * 365, 0.004, date(2026, 12, 18)):
        add("NZL", "fx_usd_d", "ecb_fx", d, v, "D")            # NZ$ per US$
        add("AUS", "fx_usd_d", "ecb_fx", d, v / 1.1, "D")      # A$ per US$: NZ$ is always 1/1.1 A$... so AUD per NZD = 1/1.1
    for d, v in walk(5000, 3 * 365, 0.006, date(2026, 12, 18)):
        add("USA", "mk_sp500", "fred_markets", d, v, "D")
    for m, v in [(9, 3.0), (10, 2.5), (11, 2.25)]:
        add("NZL", "bis_policy_rate_m", "bis", date(2026, m, 1), v, "M")
    add("NZL", "rbnz_ocr_d", "rbnz", date(2026, 12, 17), 2.25, "D")
    add("NZL", "m_cpi_yoy", "oecd_kei", date(2026, 7, 1), 3.0, "Q")
    for m in range(1, 12):
        add("world", "price_gold", "wb_pinksheet", date(2026, m, 1), 3000 + 50 * m, "M")

    def run(sql, params=None):
        cur = con.execute(sql, params or [])
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    return run


def test_match_kinds():
    assert mm.match("currency:NZDUSD=X")["pair"] == ("NZD", "USD")
    assert mm.match("JPY=X")["pair"] == ("USD", "JPY")
    assert mm.match("index:^gspc")["use"] == ["mk_sp500"]
    assert mm.match("bank:RBNZ")["entity"] == "NZL"
    d = mm.match("data:NZ-CPI")
    assert d["kind"] == "data" and d["entity"] == "NZL" and d["use"] == ["m_cpi_yoy"]
    assert mm.match("NOPE.AX") is None


def test_currency_pair(q):
    got = mm.symbol(q, "NZDUSD=X", TODAY)
    s = got["series"][0]
    assert got["kind"] == "currency" and s["freq"] == "D" and s["date"] == "2026-12-18"
    nz = [r for r in q("SELECT value FROM series WHERE entity_id = 'NZL' ORDER BY period_start DESC LIMIT 1")][0]["value"]
    assert s["latest"] == pytest.approx(1 / nz, rel=1e-5)                    # US$ per NZ$
    assert s["change_1m"] is not None and s["change_1y"] is not None and len(s["points"]) > 100
    assert {(r["id"], r["entity"]) for r in got["related"]} >= {("rbnz_ocr_d", "NZL"), ("m_cpi_yoy", "NZL")}
    f = got["forecast"]
    assert f["kind"] == "range_30d" and f["low"] < f["central"] < f["high"] and 0 <= f["hit_rate"] <= 1 and f["tested"] > 100
    cross = mm.symbol(q, "NZDAUD=X", TODAY)["series"][0]
    assert cross["latest"] == pytest.approx(1 / 1.1, rel=1e-6) and cross["change_1y"] == pytest.approx(0, abs=1e-6)


def test_index_bank_commodity_and_unknown(q):
    sp = mm.symbol(q, "^GSPC", TODAY)
    assert sp["series"][0]["id"] == "mk_sp500" and sp["forecast"]["made"] == "2026-12-18"
    bank = mm.symbol(q, "bank:RBNZ", TODAY)
    assert bank["series"][0]["id"] == "rbnz_ocr_d" and bank["series"][0]["change_kind"] == "pt"
    assert bank["forecast"] is None                                           # too short for a range
    assert all(r["id"] != "rbnz_ocr_d" for r in bank["related"])              # not repeated under related
    gold = mm.symbol(q, "GC=F", TODAY)
    assert gold["series"][0]["freq"] == "M" and gold["series"][0]["period"] == "2026-11" and gold["matters_to"] == []
    assert gold["related"] == [] and gold["forecast"] is None
    assert mm.symbol(q, "ZZZ", TODAY) is None
    assert all(r["date"] >= TODAY.isoformat() for r in mm.symbol(q, "^GSPC", TODAY)["next_releases"])


def test_bundle(q):
    got = mm.bundle(q, "b1", TODAY)
    assert got["format"] == 1 and got["build"] == "b1" and not got["failed"]
    assert {"NZDUSD=X", "^GSPC", "RBNZ"} <= set(got["symbols"])


def test_calendar_stable_fields():
    vals = [2.0 + 0.1 * i for i in range(30)]                                 # a steady climb: the trend rule wins
    tr = econ_links.track_record(vals)
    assert tr["periods"] == 24 and tr["closer_share"] == 1.0 and tr["mean_miss"] < tr["no_change_mean_miss"]
    assert econ_links.track_record(vals, hold=True) is None
    assert econ_links.track_record(vals[:8]) is None
    items = [{"country": "NZL", "indicator": "nothing_here"}]
    econ_links.calendar_values(lambda *a, **k: [], items)
    assert items[0]["worldmodel_forecast"] is None and items[0]["worldmodel_track_record"] is None
