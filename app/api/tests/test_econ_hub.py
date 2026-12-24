"""The Economy hub (World now, country pages, indicator boards) on the made-up warehouse of test_economy_api."""

from datetime import date

from tests.test_economy_api import q  # noqa: F401 - the shared fixture
from worldmodel_api import econ_hub

TODAY = date(2026, 12, 8)


def test_country_page(q):  # noqa: F811
    page = econ_hub.country(q, "NZL", TODAY)
    assert page["name"] == "NZL" and page["peers"] == "OECD"
    prices = next(g for g in page["groups"] if g["name"] == "Prices")
    assert any("1–3% band" in s for s in prices["findings"])
    assert all(link["href"].startswith("/") for g in page["groups"] for link in g["links"])
    money = next(g for g in page["groups"] if g["name"] == "Money and credit")
    assert any("NZL" in link["href"] for link in money["links"])


def test_board(q):  # noqa: F811
    b = econ_hub.board(q, "cpi", "Every country", 12, today=TODAY)
    ids = {r["entity_id"] for r in b["rows"]}
    assert ids == {"NZL", "USA", "FJI", "FRA"}
    assert b["freq"] == "M" and b["columns"][-1] == "2026-11"
    us = next(r for r in b["rows"] if r["entity_id"] == "USA")
    assert us["latest"]["value"] == 2.7 and us["change_year"] is not None
    assert b["line"] == 3.0  # inflation: the 2% mark plus one
    assert econ_hub.board(q, "nope", None, today=TODAY) is None


def test_world(q):  # noqa: F811
    w = econ_hub.world(q, TODAY)
    rates = next(t for t in w["tiles"] if t["id"] == "rates")
    assert rates["text"] == "1 / 0"
    assert any(r["entity_id"] == "NZL" and r["figure"] == "rate" for r in w["latest"])


def test_good_rank():
    vals = {"A": 1.0, "B": 2.0, "C": 3.0, "D": 4.0, "E": 5.0}
    assert econ_hub._good_rank("up", vals, "E") == (1, 5)
    assert econ_hub._good_rank("down", vals, "E") == (5, 5)
    assert econ_hub._good_rank("2", vals, "B") == (1, 5)
    assert econ_hub._good_rank(None, vals, "B") is None


def test_central_banks_and_cycles(q):  # noqa: F811
    from worldmodel_api import econ_trackers
    cb = econ_trackers.central_banks(q, TODAY)
    nz = next(b for b in cb["banks"] if b["entity_id"] == "NZL")
    assert nz["rate"] == 2.25 and nz["last_move"] == {"month": "2026-11", "change": -0.25}
    assert ["2026-11", 1, 0] in cb["moves"]
    assert econ_trackers.phase(101, 0.2) == "expansion" and econ_trackers.phase(99, -0.1) == "contraction"
    assert econ_trackers.phase(101, -0.1) == "slowdown" and econ_trackers.phase(99, 0.3) == "recovery"
    assert econ_trackers.cycles(q, TODAY) == {"clock": [], "curves": []}
    assert econ_trackers.revisions(q, "NZL") == {"entity": "NZL", "figures": []}  # no vintages table here


def test_revisions_from_vintages():
    import duckdb
    from worldmodel_api import econ_trackers
    con = duckdb.connect()
    con.execute("CREATE TABLE vintages (source_id VARCHAR, vintage VARCHAR, retrieved_at TIMESTAMP)")
    con.execute("""CREATE TABLE observations (entity_id VARCHAR, indicator_id VARCHAR, period_start DATE, freq VARCHAR, breakdown VARCHAR,
                   variant VARCHAR, source_id VARCHAR, vintage VARCHAR, value DOUBLE, status VARCHAR)""")
    con.execute("INSERT INTO vintages VALUES ('oecd_kei', 'a', '2026-10-01'), ('oecd_kei', 'b', '2026-11-01')")
    for v, x in (("a", 2.0), ("b", 2.3)):
        con.execute("INSERT INTO observations VALUES ('NZL', 'm_cpi_yoy', '2026-07-01', 'Q', '', 'central', 'oecd_kei', ?, ?, 'E')", [v, x])

    def run(sql, params=None):
        cur = con.execute(sql, params or [])
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    r = econ_trackers.revisions(run, "NZL")
    cpi = next(f for f in r["figures"] if f["figure"] == "cpi")
    assert cpi["rows"] == [{"period": "2026-07", "first": 2.0, "now": 2.3, "releases": 2}]
    assert cpi["mean_abs"] == 0.3 and cpi["revised"] == 1


def test_each_figure_goes_by_its_own_source_order_and_one_rhythm():
    """A source first for one figure is not first for another; a series that stopped years ago is not "now"."""
    from datetime import date

    from worldmodel_api import economy

    def r(i, src, d, v, rk, f="M"):
        return {"i": i, "e": "NZL", "d": d, "p": d.isoformat()[:7], "f": f, "v": v, "src": src, "rk": rk}
    rows = [r("exports", "gem", date(2026, 9, 1), 1.0, 1), r("unemployment", "gem", date(2026, 9, 1), 5.4, 2),
            r("unemployment", "kei", date(2025, 7, 1), 5.0, 1, "Q"),
            r("unemployment", "kei", date(2026, 8, 1), 5.6, 1), r("unemployment", "kei", date(2026, 9, 1), 5.7, 1)]
    pts = economy._points(lambda sql, params=None: rows, ["exports", "unemployment"], ["NZL"], date(2026, 11, 1))
    assert [(p["src"], p["f"], p["v"]) for p in pts[("unemployment", "NZL")]] == [("kei", "M", 5.6), ("kei", "M", 5.7)]
    old = {("ppi", "NZL"): [r("ppi", "kei", date(2022, 7, 1), 14.8, 1, "Q")], ("wage", "NZL"): [r("wage", "x", date(2023, 1, 1), 3.0, 1, "A")]}
    assert economy._pick({"use": ["ppi"]}, old, "NZL", date(2026, 11, 1)) is None
    assert economy._pick({"use": ["wage"]}, old, "NZL", date(2026, 11, 1))[0] == "wage"
    assert economy._change("pct", -6000, 144000) is None and economy._change("pct", 110, 100) == 10
