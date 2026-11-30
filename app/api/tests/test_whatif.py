"""What if it's cut: trade through a chokepoint from two-sided routes, cables left per landing
country, and a country's own list. Small in-memory warehouse."""

import json
from datetime import date

import duckdb

from worldmodel_api import whatif


def make_q():
    con = duckdb.connect()
    con.execute("""CREATE TABLE series (entity_id VARCHAR, indicator_id VARCHAR, period_start DATE, breakdown VARCHAR, variant VARCHAR, value DOUBLE)""")
    con.execute("CREATE TABLE geo_features (layer_id VARCHAR, feature_id VARCHAR, name VARCHAR, countries VARCHAR, props VARCHAR)")
    y = date(2024, 1, 1)
    trade = {("QAT", "JPN"): 80, ("QAT", "KWT"): 10, ("QAT", "IND"): 10, ("NZL", "CHN"): 60, ("NZL", "AUS"): 30, ("NZL", "QAT"): 10}
    for (a, b), v in trade.items():
        con.execute("INSERT INTO series VALUES (?, 'tgx_27', ?, ?, 'central', ?)", [a, y, f"partner={b}", v])
    for e in ("QAT", "NZL"):
        con.execute("INSERT INTO series VALUES (?, 'tgx_27', ?, '', 'central', 100)", [e, y])
    for fid, cs, props in [("sx", "NZL,AUS,FJI", {}), ("tasman", "NZL,AUS", {}), ("kiri", "KIR,FJI", {}), ("new", "NZL,USA", {"planned": True})]:
        con.execute("INSERT INTO geo_features VALUES ('cables', ?, ?, ?, ?)", [fid, fid.title(), cs, json.dumps(props)])

    def q(sql, params=None):
        cur = con.execute(sql, params or [])
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    return q


def test_hormuz_shares():
    got = whatif.chokepoint(make_q(), "strait of hormuz")
    by = {r["entity_id"]: r for r in got["rows"]}
    assert got["name"] == "Strait of Hormuz" and got["year"] == 2024
    assert by["QAT"]["share"] == 0.9  # Japan and India yes, Kuwait (also inside the Gulf) no
    assert by["NZL"]["share"] == 0.1 and by["QAT"]["partners"][0] == "Japan"
    assert whatif.chokepoint(make_q(), "Nowhere Strait")["error"]


def test_country_and_cables():
    c = whatif.country(make_q(), "NZL")
    assert c["chokepoints"][0]["name"] in ("Strait of Hormuz", "Malacca Strait", "Taiwan Strait", "Bab el-Mandeb Strait", "Suez Canal", "Panama Canal", "Bosporus Strait")
    hz = next(x for x in c["chokepoints"] if x["name"] == "Strait of Hormuz")
    assert hz["share"] == 0.1 and hz["rank"] == 2
    cut = whatif.network_cut(make_q(), "cables", "sx")
    by = {r["entity_id"]: r for r in cut["rows"]}
    assert by["NZL"]["left"] == 1 and by["FJI"]["left"] == 1 and by["AUS"]["had"] == 2  # the planned cable is not counted
    assert whatif.network_cut(make_q(), "cables", "kiri")["rows"][0] == {**whatif.network_cut(make_q(), "cables", "kiri")["rows"][0], "entity_id": "KIR", "left": 0}
    assert whatif.options(make_q())["cables"][0]["id"] in ("kiri", "new", "sx", "tasman")
