"""What comes before fighting: pressures scored month by month, the league table, the watch list and the
research notes, on a made-up warehouse where drought is followed by fighting and elections are not."""

import math
import random
from datetime import date

import duckdb
import pytest
from worldmodel_contract import pressures as PC
from worldmodel_contract import research as R

from worldmodel_api import pressures as P

COUNTRIES = ["SDN", "ETH", "KEN", "SOM", "NGA", "MLI", "NER", "TCD", "UGA", "TZA", "MOZ", "ZMB", "MWI", "BFA", "SEN", "GHA"]


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    P.forget()
    P._check_cache.clear()


def month(k: int) -> date:
    return date(k // 12, k % 12 + 1, 10)


def warehouse(seed: int = 3) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("""CREATE TABLE conflict_events (event_id VARCHAR, entity_id VARCHAR, day DATE, kind VARCHAR, deaths DOUBLE,
                   source_id VARCHAR, lat DOUBLE, lon DOUBLE)""")
    con.execute("""CREATE TABLE events (event_id VARCHAR, entity_id VARCHAR, kind VARCHAR, subkind VARCHAR, title VARCHAR,
                   start_date DATE, deaths DOUBLE, source_id VARCHAR, end_date DATE, size DOUBLE, size_unit VARCHAR,
                   damage_usd DOUBLE, place VARCHAR, url VARCHAR)""")
    con.execute("""CREATE TABLE series (entity_id VARCHAR, indicator_id VARCHAR, source_id VARCHAR, period_start DATE, freq VARCHAR,
                   status VARCHAR, variant VARCHAR, breakdown VARCHAR, value DOUBLE)""")
    rnd = random.Random(seed)
    k0, k1 = 2000 * 12, 2024 * 12 + 11
    ev, ser, oth = [], [], []
    for e in COUNTRIES:
        spei = 0.0
        dry_until = -1
        for k in range(k0, k1 + 1):
            spei = 0.7 * spei + rnd.gauss(0, 0.7)
            if rnd.random() < 0.02:
                spei = -2.5  # a drought begins
            ser.append((e, "pr_spei3_farm", "era5_drought", month(k).replace(day=1), "M", "E", "central", "", spei))
            if spei <= -1.5:
                dry_until = k + 4
            base = 3 if e in ("SDN", "SOM") else 0.5
            lam = base * (20 if k <= dry_until and k > dry_until - 4 else 1)
            deaths = max(0, int(rnd.expovariate(1 / lam))) if rnd.random() < 0.6 else 0
            ev.append((f"{e}{k}", e, month(k), "state", float(deaths), "ucdp_ged", 0.0, 0.0))
        for y in range(2000, 2025, 4):  # elections every 4 years, nothing to do with fighting
            oth.append((f"el{e}{y}", e, "election", "general", "Vote", date(y, 5, 1), None))
        for y in range(1995, 2025):
            ser.append((e, "gdp_per_capita_usd", "wdi", date(y, 1, 1), "A", "E", "central", "", 900.0 if e in COUNTRIES[:8] else 6000.0))
            ser.append((e, "gdp_growth", "wdi", date(y, 1, 1), "A", "E", "central", "", rnd.gauss(4, 2)))
    con.executemany("INSERT INTO conflict_events VALUES (?, ?, ?, ?, ?, ?, ?, ?)", ev)
    con.executemany("INSERT INTO events (event_id, entity_id, kind, subkind, title, start_date, deaths) VALUES (?, ?, ?, ?, ?, ?, ?)", oth)
    con.executemany("INSERT INTO series VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", ser)
    return con


def qf(con):
    def q(sql, params=None):
        cur = con.execute(sql, params or [])
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    return q


def test_a_flood_two_sources_list_counts_once():
    con = warehouse()
    con.executemany("INSERT INTO events (event_id, entity_id, kind, subkind, title, start_date, deaths, source_id) VALUES (?, ?, 'disaster', ?, ?, ?, ?, ?)",
                    [("f1", "KEN", "riverine flood", "River flood, Tana River", date(2024, 4, 20), 294.0, "emdat"),
                     ("f2", "KEN", "flood", "2024 Kenya floods", date(2024, 4, 21), 280.0, "wikidata")])
    raw, _score, _unit = P._b_floods(qf(con), {}, 2024 * 12 + 11)
    assert raw["KEN"] == {2024 * 12 + 3: 294.0}


def test_scores_are_unusual_for_the_country_and_capped():
    z = P.own_z({k: float(k % 10) for k in range(100)})
    assert max(z.values()) <= PC.CAP and min(z.values()) >= -PC.CAP
    assert P.own_z({1: 1.0}) == {}
    # a yearly figure is only used from the next year on
    s = P._spread_year({2010: 5.0})
    assert min(s) == 2011 * 12 and len(s) == 12


def test_panel_check_watch_and_timeline():
    q = qf(warehouse())
    pn = P.panel(q, "b1")
    assert P.panel(q, "b1") is pn
    assert {"drought", "elections"} <= set(pn["score"]) and "recession" in pn["score"]
    # dry months score high
    assert any(v >= PC.HIGH for v in pn["score"]["drought"]["SDN"].values())
    got = P.check(pn, "deaths")
    rows = {r["id"]: r for r in got["rows"]}
    assert rows["drought"]["ratio"] > 1.15 and rows["drought"]["clear"]
    assert rows["drought"]["research"] == "pressure.drought"
    assert rows["elections"]["ratio"] < rows["drought"]["ratio"]
    assert got["rows"][0]["ratio"] >= got["rows"][-1]["ratio"]
    # splits by condition: poorer and richer countries each get their own table
    poor = P.check(pn, "deaths", "income", "yes")
    rich = P.check(pn, "deaths", "income", "no")
    assert poor["where_label"] != rich["where_label"]
    # fighting starts and any fighting run on the same table
    assert P.check(pn, "any")["rows"]
    P.check(pn, "start")
    m = P.map_month(pn, None, "count")
    assert m["rows"] and all("high" in r for r in m["rows"])
    m = P.map_month(pn, "2010-06", "drought")
    assert all(r["shown"].startswith("SPEI") for r in m["rows"])
    t = P.timeline(pn, "SDN", 60)
    assert len(t["months"]) == 60 and t["strips"] and len(t["deaths"]) == 60
    assert any(c["id"] == "income" and c["holds"] for c in t["conditions"])
    w = P.watch(pn, {"SDN": {"fighting": 12.0}})
    assert all(r["count"] >= 1 for r in w["rows"])
    meta = P.meta(pn)
    assert len(meta["pressures"]) == len(PC.PRESSURES) and meta["latest"] <= "2024-12"


def test_ours_reads_the_check_for_research_notes():
    q = qf(warehouse())
    pn = P.panel(q, "b2")
    o = P.ours(pn, "b2", "pressure.drought")
    assert o and o["value"] > 1 and "times" in o["text"] and o["href"].startswith("/wars")
    assert P.ours(pn, "b2", "pressure.nothing") is None
    c = P.ours(pn, "b2", "condition.income")
    assert c is None or "times usual" in c["text"]


def test_start_rows_only_quiet_months():
    q = qf(warehouse())
    pn = P.panel(q, "b3")
    rows = P.start_rows(pn, 2003 * 12, 2023 * 12)
    assert rows and all(len(x) == len(P.START_ABOUT) for _e, _k, x, _y in rows)
    assert all(y in (0, 1) for *_, y in rows)
    d = pn["deaths"]
    for e, k, _x, _y in rows[:50]:
        assert sum(d[e].get(j, 0) for j in range(k - 11, k + 1)) < 10


def test_research_notes_cover_every_pressure():
    for p in PC.PRESSURES:
        n = R.note(PC.research_key(p["id"]))
        assert n and n["studies"], p["id"]
    assert R.note("forecast.fighting.drought")["main"] == "pressure.drought"
    assert math.isfinite(len(R.studies()))


def _table(pairs, hs, bases, names, odds=False):
    return {"n": len(pairs), "pairs": pairs}


def test_fighting_forecast_takes_pressures_only_when_better(monkeypatch):
    from worldmodel_api import event_models as EM
    from worldmodel_contract import local
    q = qf(warehouse())
    by, last = EM.monthly_deaths(q)
    monkeypatch.setattr(local, "load_settings", lambda: {"pressures_on": True, "pressures_in_forecast": "better"})
    got = EM.fighting_extra(q, by, last)
    assert got and "drought" in got["keep"] and got["about"]["miss_with"] < got["about"]["miss_without"]
    assert "elections" not in got["keep"]
    now = EM.fighting_now(q)
    assert now and all(any(p["k"] == "drought" for p in r["inputs"]["parts"]) for r in now)
    assert all(r["inputs"]["b"] == round(got["final"][0], 5) for r in now)
    bt = EM.fighting_backtest(q, {}, _table)
    assert bt["pressures"]["kept"][0]["research"].startswith("pressure.")
    monkeypatch.setattr(local, "load_settings", lambda: {"pressures_on": True, "pressures_in_forecast": "none"})
    assert EM.fighting_extra(q, by, last) is None
    assert all(len(r["inputs"]["parts"]) == 3 for r in EM.fighting_now(q))


def test_fighting_starts_forecast(monkeypatch):
    from worldmodel_api import event_models as EM
    from worldmodel_contract import local
    monkeypatch.setattr(local, "load_settings", lambda: {"pressures_on": True})
    q = qf(warehouse())
    bt = EM.fighting_start_backtest(q, {}, _table)
    assert bt and bt["n"] > 50 and all(0 <= p["p"] <= 1 for p in bt["pairs"])
    now = EM.fighting_start_now(q)
    for r in now:
        assert r["family"] == "fighting_start" and r["f"] >= EM.START_SHOW and r["inputs"]["link"] == "logit"
        assert [p["k"] for p in r["inputs"]["parts"]][:2] == ["count", "next_door"]
    acts = EM.fighting_start_actuals(q, [{"entity": "SDN", "origin": "2023-01", "target": "2023-07"}])
    assert acts.get(("SDN", "2023-07")) in (0, 1)
    assert "fighting_start" in EM.FAMILIES and EM.about(q, "fighting_start", "start_6m")["unit"] == "chance"


def test_endpoints_on_the_sample_warehouse(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from worldmodel_api import core, main, userdata
    from worldmodel_api.warehouse import SAMPLE, Warehouse
    core.warehouse = Warehouse(str(SAMPLE))
    c = TestClient(main.app)
    m = c.get("/api/v1/pressures/meta").json()
    assert len(m["pressures"]) == len(PC.PRESSURES) and m["conditions"]
    assert c.get("/api/v1/pressures/map", params={"pressure": "count"}).status_code == 200
    assert c.get("/api/v1/pressures/map", params={"pressure": "nope"}).status_code == 404
    assert "rows" in c.get("/api/v1/pressures/check").json()
    assert "rows" in c.get("/api/v1/pressures/watch").json()
    assert c.get("/api/v1/pressures/country/NZL").status_code == 200
    r = c.get("/api/v1/research", params={"at": "forecast.fighting.drought,pressure.heat,nothing.here"}).json()
    assert set(r["notes"]) == {"forecast.fighting.drought", "pressure.heat"}
    assert r["notes"]["pressure.heat"]["studies"] and r["notes"]["pressure.heat"]["ours_key"] == "pressure.heat"
    s = c.get("/api/v1/research/studies").json()["studies"]
    assert s and all(s[i]["year"] >= s[i + 1]["year"] for i in range(len(s) - 1))
    userdata.save_settings({"research_links": False, "pressures_on": False})
    assert c.get("/api/v1/research", params={"at": "pressure.heat"}).json()["off"]
    assert c.get("/api/v1/pressures/meta").status_code == 404
