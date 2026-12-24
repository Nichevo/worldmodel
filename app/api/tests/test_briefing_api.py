"""The Briefing, the map's events and news watch words."""

import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from worldmodel_api import briefing, main
from worldmodel_api.warehouse import SAMPLE, Warehouse
from worldmodel_api import core

WORDS = ["coup", "protest", "protests", "martial law", "ceasefire", "earthquake"]


def _news(key, day, headline, ents, outlet="RNZ", score=0.4, source="feeds"):
    return {"key": key, "kind": "news", "source": source, "outlet": outlet, "date": day, "headline": headline,
            "detail": "", "url": f"https://x/{key}", "entities": ents, "score": score, "tone": "bad"}


def test_matched_words_whole_words_and_phrases():
    assert briefing.matched("Army declares MARTIAL   law after coup attempt", WORDS) == ["coup", "martial law"]
    assert briefing.matched("Coupon prices", WORDS) == []
    assert briefing.matched("Protests spread", WORDS) == ["protests"]


def test_matched_skips_figurative_and_sport_uses():
    ws = ["coup", "invasion", "resigns", "protest", "earthquake"]
    rugby = ("Best heads to Eels and Turbo brothers re-sign with Manly. Parramatta has pulled off a major recruitment "
             "coup with New South Wales centre Bradman Best to join the club from Newcastle in 2028.")
    assert briefing.matched(rugby, ws) == []
    assert briefing.matched("Pitch invasion mars derby", ws) == []
    assert briefing.matched("Coach resigns after the season", ws) == []
    assert briefing.matched("Fans protest club owner after league match", ws) == []
    # a coup in a sport story with no unrest words is skipped; the same word with troops still counts
    assert briefing.matched("Club stages boardroom coup", ws, topic="Sport") == []
    assert briefing.matched("Army coup: soldiers seize state television", ws) == ["coup"]
    assert briefing.matched("Prime minister resigns", ws) == ["resigns"]
    assert briefing.matched("Earthquake stops test match", ws, url="https://x.com/sport/1") == ["earthquake"]


def test_borrowed_words_and_background_are_not_events():
    ws = ["massacre", "tsunami", "outbreak", "ceasefire", "eruption", "flood"]
    assert briefing.matched("England crushes Australia to level T20 series in Gold Coast massacre", ws) == []
    assert briefing.matched("Minister accuses government over 'tsunami of cyber-attacks'", ws) == []
    assert briefing.matched("Airline flies again 35 years after outbreak of civil war", ws) == []
    assert briefing.matched("Outbreak of measles in Suva", ws) == ["outbreak"]
    assert briefing.matched("Tsunami hits Tonga after eruption of volcano", ws) == ["tsunami", "eruption"]
    story = {**_news("g", "2026-11-05", "Drone hits school in Kyiv", ["UKR"], "BBC World"), "detail": "It comes days before a ceasefire."}
    assert briefing.watch_hits([story], ws, "2026-11-01") == []
    assert [h["word"] for h in briefing.watch_hits([story], ws, "2026-11-01", headline_only=False)] == ["ceasefire"]


def test_watch_hits_merge_outlets_place_and_confirm():
    items = [
        _news("a", "2026-11-05", "Coup in Niamey as soldiers seize power", ["NER"], "BBC World", 0.5),
        _news("b", "2026-11-05", "Soldiers stage coup in Niger", ["NER"], "The Guardian, world"),
        _news("c", "2026-11-04", "Protest in Suva over prices", ["FJI"], "RNZ"),
        _news("d", "2026-10-01", "Old coup news", ["NER"], "RNZ"),  # before the window
        _news("e", "2026-11-05", "A coup somewhere", [], "RNZ"),  # no country
        _news("f", "2026-11-05", "Coup talk", ["NER"], "GDELT", source="gdelt"),  # counts, not reports
    ]
    cities = {"NER": [("Niamey", 13.5, 2.1)], "FJI": [("Suva", -18.1, 178.4)]}
    confirm = [{"entity_id": "NER", "kind": "coup", "start_date": date(2026, 11, 6), "title": "2026 Niger coup"}]
    hits = briefing.watch_hits(items, WORDS, "2026-11-01", cities=cities, confirm=confirm)
    assert [h["entity_id"] for h in hits] == ["NER", "FJI"]
    ner, fji = hits
    assert ner["n_outlets"] == 2 and ner["headline"].startswith("Coup in Niamey") and ner["place"]["name"] == "Niamey"
    assert ner["confirmed"] and ner["confirmed_by"] == "2026 Niger coup" and ner["group"] == "conflict"
    assert [a["outlet"] for a in ner["articles"]] == ["BBC World", "The Guardian, world"] and ner["outlet"] == "BBC World"
    assert fji["place"]["name"] == "Suva" and not fji["confirmed"]
    two = briefing.watch_hits(items, WORDS, "2026-11-01", min_outlets=2)
    assert [h["entity_id"] for h in two] == ["NER"]


def test_crisiswatch_cards_changed_only_key_countries_first():
    rows = [{"entity_id": "AAA", "name": "Aland", "subkind": "deteriorated", "detail": "x"},
            {"entity_id": "NZL", "name": "New Zealand", "subkind": "improved", "detail": "y"},
            {"entity_id": "BBB", "name": "Bland", "subkind": "unchanged", "detail": "z"}]
    cards = briefing.crisiswatch_cards(rows, "2026-10", ["NZL"])
    assert [c["entities"][0] for c in cards] == ["NZL", "AAA"]
    assert cards[0]["tone"] == "good" and cards[1]["title"] == "Aland: deteriorated" and cards[0]["group"] == "crisiswatch"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    core.warehouse = Warehouse(str(SAMPLE))
    today = date.today()
    (tmp_path / "media" / "news").mkdir(parents=True)
    (tmp_path / "media" / "news" / "items.json").write_text(json.dumps([
        _news("n1", (today - timedelta(days=1)).isoformat(), "Coup attempt in Turkey", ["TUR"], "BBC World"),
        _news("n2", (today - timedelta(days=2)).isoformat(), "New Zealand budget announced", ["NZL"], "RNZ", 0.6),
    ]))
    with TestClient(main.app) as c:
        yield c


def test_briefing_lanes(client):
    b = client.get("/api/v1/briefing").json()
    assert set(b["lanes"]) == {"happening", "found", "due", "yours"}
    happening = b["lanes"]["happening"]
    watch = [c for c in happening if c["group"] == "watch"]
    assert watch and watch[0]["entities"] == ["TUR"] and watch[0]["word"] == "coup"
    assert any(c["group"] == "news" and c["entities"] == ["NZL"] for c in happening)
    assert all(c["kind"] in ("feed", "find", "event", "due", "yours") for lane in b["lanes"].values() for c in lane)
    assert b["days"] == 7 and b["names"]["NZL"]


def test_map_events_window_and_latest(client):
    today = date.today().isoformat()
    week = (date.today() - timedelta(days=7)).isoformat()
    m = client.get("/api/v1/map-events", params={"start": week, "end": today}).json()
    assert [w["entity_id"] for w in m["watch"]] == ["TUR"] and "coup" in m["words"]
    old = client.get("/api/v1/map-events", params={"start": "2016-07-01", "end": "2016-07-31"}).json()
    assert any(e["kind"] == "coup" and e["entity_id"] == "TUR" and e["group"] == "conflict" for e in old["events"])
    assert client.get("/api/v1/map-events", params={"start": today, "end": week}).status_code == 422
    latest = client.get("/api/v1/entities/NZL/latest").json()
    assert latest["crisiswatch"] is None and any(c["group"] == "news" for c in latest["cards"])
    # Watch words come from Settings.
    client.put("/api/v1/settings", json={"news_watch_words": "budget"})
    m = client.get("/api/v1/map-events", params={"start": week, "end": today}).json()
    assert [w["entity_id"] for w in m["watch"]] == ["NZL"]


def test_outages_reach_the_world_map_from_twelve_hours_and_have_their_own_colour(monkeypatch):
    import duckdb

    from worldmodel_api.routes import briefing as routes
    con = duckdb.connect()
    con.execute("CREATE TABLE entities (entity_id VARCHAR, short_name VARCHAR)")
    text = ("event_id", "entity_id", "source_id", "kind", "subkind", "title", "precision", "size_unit", "place", "url", "detail", "color")
    con.execute("CREATE TABLE events (" + ", ".join(
        f"{c} {'VARCHAR' if c in text else 'DATE' if c.endswith('_date') else 'DOUBLE'}" for c in routes.EVENT_COLUMNS) + ")")
    for i, (ent, source, size, unit) in enumerate([("TUN", "ioda", 360.7, "hours"), ("TUV", "ioda", 2.3, "hours"),
                                                   ("IRQ", "cloudflare_radar", None, None)]):
        con.execute("INSERT INTO events (event_id, entity_id, source_id, kind, title, start_date, size, size_unit) "
                    "VALUES (?, ?, ?, 'outage', 'Internet outage', DATE '2026-12-08', ?, ?)", [str(i), ent, source, size, unit])
    monkeypatch.setattr(routes, "rows", lambda sql, params=None: [
        dict(zip([c[0] for c in cur.description], r)) for cur in [con.execute(sql, params or [])] for r in cur.fetchall()])
    world = routes._starting("2026-12-01", "2026-12-31")
    assert {e["entity_id"] for e in world} == {"TUN", "IRQ"} and {e["group"] for e in world} == {"outage"}
    assert [e["entity_id"] for e in routes._starting("2026-12-01", "2026-12-31", "TUV")] == ["TUV"]  # its own list has them all


def test_news_cards_put_the_newest_day_first():
    """A week-old Wikipedia item scores higher than today's feed headline, but today's comes first."""
    from worldmodel_api.briefing import news_cards
    items = [{"kind": "news", "source": "wikipedia", "key": "w1", "headline": "Old", "date": "2026-11-03", "score": 0.55},
             {"kind": "news", "source": "feeds", "key": "f1", "headline": "New", "date": "2026-11-10", "score": 0.35},
             {"kind": "news", "source": "feeds", "key": "f2", "headline": "Newer but minor", "date": "2026-11-10", "score": 0.3}]
    assert [c["title"] for c in news_cards(items, "2026-11-01", 8)][:2] == ["New", "Newer but minor"]
