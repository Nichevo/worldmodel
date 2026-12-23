"""Crowd list: questions a site gave no chance for (Metaculus since its 2026 API rules), and those left out as good as settled."""

from datetime import datetime, timedelta

import duckdb
import pytest

from worldmodel_api import crowd


@pytest.fixture()
def rows():
    con = duckdb.connect()
    con.execute("""CREATE TABLE crowd_questions (question_key VARCHAR, site VARCHAR, title VARCHAR, url VARCHAR, kind VARCHAR,
                   category VARCHAR, countries VARCHAR, indicator_id VARCHAR, created TIMESTAMP, closes TIMESTAMP,
                   resolved_at TIMESTAMP, status VARCHAR, resolution VARCHAR, chance DOUBLE, volume DOUBLE,
                   forecasters INTEGER, comments INTEGER, options VARCHAR)""")
    con.execute("CREATE TABLE crowd_points (question_key VARCHAR, at_time TIMESTAMP, chance DOUBLE, lower DOUBLE, upper DOUBLE, origin VARCHAR)")
    con.execute("""INSERT INTO crowd_questions (question_key, site, title, kind, countries, status, chance, forecasters, volume, options) VALUES
        ('metaculus:1', 'metaculus', 'Hidden one', 'binary', 'NZL', 'open', NULL, 4000, NULL, NULL),
        ('metaculus:2', 'metaculus', 'Hidden two', 'numeric', '', 'open', NULL, 3000, NULL, NULL),
        ('metaculus:3', 'metaculus', 'Saved before', 'binary', '', 'open', NULL, 2000, NULL, NULL),
        ('polymarket:4', 'polymarket', 'Market', 'binary', 'NZL', 'open', 0.4, NULL, 1000, NULL)""")
    con.execute("INSERT INTO crowd_points VALUES ('metaculus:3', '2026-11-01', 0.2, NULL, NULL, 'app')")

    def run(sql, params):
        cur = con.execute(sql, params)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    return run


def test_with_chance_leaves_out_questions_without_one(rows):
    every = crowd.questions(rows, sort="busy")
    assert every["total"] == 4
    got = crowd.questions(rows, sort="busy", with_chance=True)
    assert [i["question_key"] for i in got["items"]] == ["metaculus:3", "polymarket:4"]
    assert got["items"][0]["chance"] == 0.2  # the last saved chance stands in


def test_no_chance_counts_per_site(rows):
    assert crowd.questions(rows)["no_chance"] == {"metaculus": {"open": 3, "without": 2}}


def test_country_card_shows_only_questions_with_a_chance(rows):
    assert [q["question_key"] for q in crowd.country(rows, "NZL")["questions"]] == ["polymarket:4"]


def test_same_question_elsewhere_comes_as_whole_rows(rows):
    """The question page lists these with CrowdRow, which reads countries (a list), kind and site_name."""
    rec = {"question_key": "metaculus:9", "site": "metaculus", "title": "Market", "countries": ["NZL"]}
    got = crowd.similar(rows, rec)
    assert [g["question_key"] for g in got] == ["polymarket:4"]
    assert got[0]["countries"] == ["NZL"] and got[0]["kind"] == "binary" and got[0]["site_name"]
    assert "match" in got[0] and "change" in got[0]


@pytest.fixture()
def settled(rows):
    """One of each: a no-hoper, one that just became near-certain, one past its closing day, and one still open."""
    day = lambda n: (datetime.now() + timedelta(days=n)).isoformat(" ", "seconds")  # noqa: E731
    con = duckdb.connect()
    con.execute("""CREATE TABLE crowd_questions (question_key VARCHAR, site VARCHAR, title VARCHAR, url VARCHAR, kind VARCHAR,
                   category VARCHAR, countries VARCHAR, indicator_id VARCHAR, created TIMESTAMP, closes TIMESTAMP,
                   resolved_at TIMESTAMP, status VARCHAR, resolution VARCHAR, chance DOUBLE, volume DOUBLE,
                   forecasters INTEGER, comments INTEGER, options VARCHAR)""")
    con.execute("CREATE TABLE crowd_points (question_key VARCHAR, at_time TIMESTAMP, chance DOUBLE, lower DOUBLE, upper DOUBLE, origin VARCHAR)")
    for key, title, closes, chance, before in (("no_hope", "Will an actor win in 2028?", 700, 0.001, 0.001), ("just_now", "Will it happen?", 30, 0.98, 0.4),
                                               ("past", "Will prices rise 3.8% in November?", -3, 1.0, 0.15), ("open", "Will rates rise in January?", 30, 0.8, 0.6)):
        con.execute("INSERT INTO crowd_questions (question_key, site, title, kind, countries, status, chance, volume, closes) VALUES (?, 'polymarket', ?, 'binary', 'NZL', 'open', ?, 1, ?)",
                    [key, title, chance, day(closes)])
        con.execute("INSERT INTO crowd_points VALUES (?, ?, ?, NULL, NULL, 'refresh')", [key, day(-8), before])

    def run(sql, params):
        cur = con.execute(sql, params)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    return run


def test_settled_questions_are_left_out_and_counted(settled):
    keys = lambda got: {i["question_key"] for i in got["items"]}  # noqa: E731
    got = crowd.questions(settled)
    assert keys(got) == {"just_now", "open"} and got["total"] == 2 and got["hidden_sure"] == 1
    assert keys(crowd.questions(settled, near_sure=True)) == {"no_hope", "just_now", "open"}
    assert keys(crowd.questions(settled, q="actor")) == {"no_hope"}  # a search finds everything open
    assert keys(crowd.questions(settled, only_followed=True, follow=["no_hope"])) == {"no_hope"}
    waiting = crowd.questions(settled, status="closed")
    assert keys(waiting) == {"past"} and waiting["hidden_sure"] == 0
    assert {(c["status"], c["n"]) for c in got["counts"]} == {("open", 3), ("closed", 1)}
    assert {q["question_key"] for q in crowd.country(settled, "NZL")["questions"]} == {"just_now", "open"}


def test_moves_leave_out_questions_past_their_closing_day(settled):
    assert [m["question_key"] for m in crowd.moves(settled)] == ["just_now", "open"]
