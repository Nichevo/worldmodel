"""Country stress now: parts read from a small database, news and advisories, the score on its
0-10 scales, the week's change and the 'jumping together' flag."""

from datetime import date, timedelta

import duckdb

from worldmodel_api import stress

TODAY = date(2026, 11, 30)


def make_rows():
    con = duckdb.connect()
    con.execute("""CREATE TABLE conflict_events (event_id VARCHAR, entity_id VARCHAR, day DATE, kind VARCHAR, source_id VARCHAR,
                   deaths INTEGER)""")
    con.execute("CREATE TABLE events (entity_id VARCHAR, kind VARCHAR, subkind VARCHAR, start_date DATE)")
    n = 0
    for back in range(0, 40):
        d = TODAY - timedelta(days=back)
        n += 1
        # Sudan: steady heavy fighting; this week far more protests
        con.execute("INSERT INTO conflict_events VALUES (?, 'SDN', ?, 'battle', 'acled', 40)", [f"s{n}", d])
        if back < 7:
            for k in range(6):
                con.execute("INSERT INTO conflict_events VALUES (?, 'SDN', ?, 'protest', 'acled', 0)", [f"p{n}-{k}", d])
    con.execute("INSERT INTO events VALUES ('SDN', 'outage', 'shutdown', ?)", [TODAY - timedelta(days=2)])
    con.execute("INSERT INTO events VALUES ('SDN', 'crisiswatch', 'deteriorated', '2026-11-01'), ('NZL', 'crisiswatch', 'unchanged', '2026-11-01')")

    def rows(sql, params=None):
        cur = con.execute(sql, params or [])
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    return rows


def test_part_scales():
    log = {"scale": "log", "cap": 3000}
    assert stress.part_score(log, 0) == 0 and stress.part_score(log, 3000) == 10 and stress.part_score(log, 99999) == 10
    assert 4 < stress.part_score(log, 50) < 6
    steps = {"scale": "steps", "steps": {2: 3.3, 4: 10}}
    assert stress.part_score(steps, 4) == 10 and stress.part_score(steps, None) == 0


def test_compute_scores_and_flags():
    news = [{"source": "feeds", "date": (TODAY - timedelta(days=1)).isoformat(), "entities": ["SDN"]} for _ in range(3)]
    news.append({"source": "gdelt", "date": TODAY.isoformat(), "entities": ["SDN"], "headline": "News about Sudan up 5 times this week"})
    adv = {"countries": {"SDN": {"strictest": {"level": 4, "by": ["nz"]}}, "NZL": {"strictest": None}}}
    changes = [{"date": (TODAY - timedelta(days=2)).isoformat(), "entity": "SDN", "register": "nz", "from": 3, "to": 4}]
    got = stress.compute(make_rows(), news, adv, changes, today=TODAY, names={"SDN": "Sudan"})
    by = {r["entity_id"]: r for r in got["countries"]}
    sdn = by["SDN"]
    assert sdn["rank"] == 1 and sdn["name"] == "Sudan" and sdn["score"] > 7
    assert sdn["parts"]["fighting"]["value"] == 1200 and sdn["parts"]["crisiswatch"]["score"] == 10
    assert sdn["parts"]["news"]["value"] == 4  # the GDELT spike: 5 times, less 1
    assert set(sdn["jumping"]) >= {"unrest", "outages", "advisories", "news", "crisiswatch"} and sdn["together"]
    assert "fighting" not in sdn["jumping"]  # steady, not jumping
    assert sdn["week_change"] > 0
    assert by["NZL"]["score"] <= 1 and not by["NZL"]["together"]
    # without the pressures panel: the counts and ratings only (attention left out where nothing is kept)
    assert [p["id"] for p in got["parts"]] == ["fighting", "unrest", "outages", "crisiswatch", "advisories", "news", "attention"]
    # the points add up to the score, and each part says where it is from and how it is scaled
    assert abs(sum(v["points"] for v in sdn["parts"].values() if v["points"] is not None) - sdn["score"]) < 0.06
    assert sdn["parts"]["attention"]["score"] is None and sdn["known"] == 6
    assert all(p["source"] and p["how"] and p["upto"] for p in got["parts"] if p["id"] != "attention")
    assert len(sdn["weeks"]) == stress.WEEKS and sdn["weeks"][-1] == sdn["score"]
    assert sdn["groups"]["violence"] > 0 and sdn["main"] in ("violence", "unrest")


def fake_panel(k: int) -> dict:
    """A small pressures panel: Sudan in drought and with an election, Kenya with three pressures high and no fighting."""
    score = {"drought": {"SDN": {k: 3.0, k - 1: 1.0}, "KEN": {k: 2.0}}, "elections": {"SDN": {k: 2.0}, "KEN": {k: 2.0}},
             "staple_prices": {"KEN": {k: 1.6}}, "heat": {"KEN": {k: -1.0}}}
    raw = {"drought": {"SDN": {k: -1.8}, "KEN": {k: -1.4}}, "staple_prices": {"KEN": {k: 30.0}}, "heat": {"KEN": {k: -0.5}}}
    return {"score": score, "raw": raw, "deaths": {"SDN": {k: 1200.0, k - 1: 900.0}, "KEN": {k: 3.0}}, "unrest": {"SDN": {k: 40.0}},
            "last": k, "names": {"SDN": "Sudan", "KEN": "Kenya"}, "unit": {}, "cond": {}, "first": 0}


def test_pressure_parts_and_building_up():
    k = stress.mk(TODAY) - 1
    got = stress.compute(make_rows(), [], None, [], today=TODAY, names={"SDN": "Sudan", "KEN": "Kenya"}, pn=fake_panel(k))
    by = {r["entity_id"]: r for r in got["countries"]}
    sdn, ken = by["SDN"], by["KEN"]
    assert len(got["parts"]) == 20 and got["pressures_month"] == stress.ym(k)
    assert sdn["parts"]["drought"]["score"] == 7.5 and sdn["parts"]["drought"]["shown"].startswith("SPEI")
    assert "drought" in sdn["jumping"]  # crossed high this month
    # a measured pressure with no figure is left out; an event pressure with none counts as 0
    assert sdn["parts"]["staple_prices"]["score"] is None and sdn["parts"]["staple_prices"]["shown"] == "no figure"
    assert ken["parts"]["quakes"]["score"] == 0
    assert ken["parts"]["heat"]["score"] == 0  # below usual counts as 0
    assert ken["high"] == 3 and ken["building_up"] and not sdn["building_up"]
    assert abs(sum(v["points"] or 0 for v in ken["parts"].values()) - ken["score"]) < 0.06
    # Settings > stress parts = original: the six parts of before
    orig = stress.compute(make_rows(), [], None, [], today=TODAY, pn=fake_panel(k), original=True)
    assert [p["id"] for p in orig["parts"]] == ["fighting", "unrest", "outages", "crisiswatch", "advisories", "news"]


def test_past_view():
    k = stress.mk(TODAY) - 1
    pn = fake_panel(k)
    cfg = {**stress.catalogue.stress_now(), "past_from": TODAY.year}
    got = stress.past(make_rows(), pn, cfg=cfg, names={"SDN": "Sudan"}, today=TODAY)
    assert got["months"][-1] == stress.ym(k) and "advisories" not in got["parts"] and "news" not in got["parts"]
    sdn = got["countries"]["SDN"]
    assert len(sdn["scores"]) == len(got["months"]) and sdn["scores"][-1] > sdn["scores"][0]
    summ = {r["entity_id"]: r for r in stress.past_summary(got, cfg, at_least=2)}
    assert summ["SDN"]["worst"]["month"] == stress.ym(k) and "violence" in summ["SDN"]["worst"]["groups"]
    assert summ["SDN"]["last_high"] == stress.ym(k)


def test_saved_days(tmp_path, monkeypatch):
    monkeypatch.setattr(stress, "_saved_path", lambda: tmp_path / "daily.json")
    stress.save_day("2026-11-23", {"SDN": 6.5})
    stress.save_day("2016-01-01", {"SDN": 1.0}, keep_days=3650)  # older than kept once a newer day is written
    stress.save_day("2026-11-30", {"SDN": 7.0})
    got = stress.load_saved()
    assert got["2026-11-23"] == {"SDN": 6.5} and "2016-01-01" not in got
    # a saved day stands in for the worked-out week ending that day
    out = stress.compute(make_rows(), [], None, [], today=TODAY, saved=got)
    sdn = next(r for r in out["countries"] if r["entity_id"] == "SDN")
    assert sdn["weeks"][-2] == 6.5


def test_endpoints_on_the_sample_warehouse(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from worldmodel_api import core, main
    from worldmodel_api.warehouse import SAMPLE, Warehouse
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setattr(stress, "_saved_path", lambda: tmp_path / "daily.json")
    core.warehouse = Warehouse(str(SAMPLE))
    stress.STRESS.clear()
    c = TestClient(main.app)
    w = c.get("/api/v1/stress", params={"ahead": "true"}).json()
    assert w["parts"] and w["groups"] and all("ahead" in r for r in w["countries"])
    assert all(p["source"] for p in w["parts"])
    p = c.get("/api/v1/stress/past").json()
    assert "months" in p and isinstance(p["countries"], list)
    if p["countries"]:
        one = c.get(f"/api/v1/stress/past/{p['countries'][0]['entity_id']}").json()
        assert len(one["scores"]) == len(one["months"]) and set(one["by_part"]) == set(one["part_ids"])
    assert c.get("/api/v1/stress/past/XXX").status_code == 404
    t = c.get("/api/v1/outlook/trouble").json()
    assert "fighting_start" in t["kinds"] and "protest_wave" in t["about"]
    assert (tmp_path / "daily.json").exists()


def test_stress_worked_out_once_and_old_answer_kept_while_new_build_made(monkeypatch):
    """Many visits at once after a new build start one piece of work, and the last build's answer is given meanwhile."""
    import threading
    import time as _t

    from worldmodel_api import busy

    s = stress.Stress()
    monkeypatch.setattr(stress, "_settings", lambda: {})
    made: list[str] = []
    gate = threading.Event()

    def slow(rows, st, _b=[0]):
        made.append("x")
        gate.wait(5)
        return {"n": len(made)}

    monkeypatch.setattr(s, "_make", slow)
    out: list = []

    def visit():
        try:
            out.append(s.kept.get(("b1", "all", True, 0), lambda: s._make(None, {}), wait=0.2))
        except busy.StillWorking:
            out.append("working")

    ts = [threading.Thread(target=visit) for _ in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert out == ["working"] * 5 and len(made) == 1  # one piece of work, visits told to ask again
    gate.set()
    for _ in range(50):
        if not s.kept.working():
            break
        _t.sleep(0.05)
    assert s.kept.get(("b1", "all", True, 0), lambda: s._make(None, {})) == {"n": 1}
    gate.clear()
    # a new build: the old answer at once while the new one is made
    assert s.kept.get(("b2", "all", True, 0), lambda: s._make(None, {}), wait=0.2) == {"n": 1}
    gate.set()
