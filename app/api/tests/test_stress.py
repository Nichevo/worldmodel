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
    assert by["NZL"]["score"] < 1 and not by["NZL"]["together"]
    assert [p["id"] for p in got["parts"]] == ["fighting", "unrest", "outages", "advisories", "news", "crisiswatch"]
