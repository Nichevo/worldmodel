"""Big events: finding them, opening from the news, a check with USGS's real formats (fixtures), the timetable,
the kept checks and the API."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from worldmodel_api import bigevents

FIX = Path(__file__).parent / "fixtures" / "bigevents"
NOW = datetime(2026, 7, 17, 20, 0, tzinfo=UTC)  # the Mexico quake of the fixtures was 14:48 UTC that day


def _fx(name: str):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


class R:
    def __init__(self, body, status: int = 200):
        self.status_code, self._body, self.content, self.headers = status, body, b"", {}

    def json(self):
        return self._body


def fake_get(url: str, params=None, headers=None):
    params = params or {}
    if url == bigevents.USGS_QUERY:
        if params.get("eventid"):
            return R(_fx("usgs_detail.json"))
        if params.get("latitude") is not None and params.get("maxradiuskm"):
            feed = _fx("usgs_feed.json")
            feed["features"] = [{"id": "us_after1", "type": "Feature", "geometry": {"type": "Point", "coordinates": [-92.8, 14.6, 20]},
                                 "properties": {"mag": 5.1, "time": 1784310000000, "place": "near", "type": "earthquake"}}]
            return R(feed)
        return R(_fx("usgs_feed.json"))
    if url.startswith("https://fixture/"):
        name = {"json/alerts.json": "alerts.json", "json/exposures.json": "exposures.json",
                "json/historical_earthquakes.json": "historical_earthquakes.json", "download/cont_mmi.json": "cont_mmi.json",
                "forecast.json": "oaf_forecast.json"}[url.split("/", 4)[4]]
        return R(_fx(name))
    if url == bigevents.GEONET_QUAKES:
        return R(_fx("geonet_quakes.json"))
    if "geonet" in url:
        return R({"features": []})
    if "gdacs" in url:
        return R({"features": []})
    if url == bigevents.GDELT_DOC:
        return R({"articles": [
            {"url": "https://example.mx/sismo", "title": "Sismo de magnitud 7.3 sacude Chiapas", "seendate": "20260717T153000Z",
             "domain": "example.mx", "language": "Spanish", "sourcecountry": "Mexico"},
            {"url": "https://example.org/a", "title": "Strong earthquake shakes southern Mexico and Guatemala",
             "seendate": "20260717T160000Z", "domain": "bbc.co.uk", "language": "English"}]})
    if url == bigevents.GNEWS_RSS:
        r = R(None)
        r.content = (b'<?xml version="1.0"?><rss><channel><item><title>Quake damages homes in Tapachula - Local Paper</title>'
                     b'<link>https://news.google.com/rss/articles/x1</link><pubDate>Fri, 17 Jul 2026 18:00:00 GMT</pubDate>'
                     b'<source url="https://local.example">Local Paper</source></item></channel></rss>')
        return r
    return R(None, 404)


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setattr(bigevents, "country_of", lambda lon, lat: "MEX" if lon is not None and lon < -80 else None)
    monkeypatch.setattr(bigevents, "_news_items", lambda: NEWS)
    monkeypatch.setattr(bigevents, "_ems_near", lambda ev: [])
    monkeypatch.setattr(bigevents, "GDELT_GAP", 0)
    from worldmodel_api import disasters

    monkeypatch.setattr(disasters, "gdacs_recent", lambda *a, **k: {"rows": []})
    return tmp_path


NEWS = [
    {"key": "news:a", "source": "feeds", "outlet": "BBC World", "date": "2026-07-17", "time": "2026-07-17T16:00:00+00:00",
     "headline": "Strong earthquake shakes southern Mexico and Guatemala", "entities": ["MEX", "GTM"], "url": "https://example.org/a"},
    {"key": "news:b", "source": "feeds", "outlet": "RNZ world", "date": "2026-07-18", "headline": "Puerto Madero residents sleep outside after quake",
     "entities": [], "url": "https://example.org/b"},
    {"key": "news:c", "source": "feeds", "outlet": "Guardian", "date": "2026-07-17", "headline": "Mexico election campaign heats up",
     "entities": ["MEX"]},
    {"key": "news:d", "source": "wikipedia", "outlet": "Wikipedia", "date": "2026-07-17", "headline": "Floods kill 12 in Kenya",
     "entities": ["KEN"]},
]


def test_kind_of_text():
    assert bigevents.kind_of_text("Magnitude 6.8 earthquake strikes Sichuan") == "EQ"
    assert bigevents.kind_of_text("Tsunami warning after quake off Japan") == "TS"
    assert bigevents.kind_of_text("Typhoon makes landfall in the Philippines") == "TC"
    assert bigevents.kind_of_text("Volcano erupts in Iceland") == "VO"
    assert bigevents.kind_of_text("Stock market tremors as prices fall") is None
    assert bigevents.kind_of_text("Budget passes parliament") is None


def test_rules_and_discover(home, monkeypatch):
    cfg = bigevents.settings_of({})
    big = {"kind": "EQ", "lon": 100, "lat": 30, "size": {"mag": 6.2}, "sources": {"usgs": "x"}}
    small_far = {"kind": "EQ", "lon": 100, "lat": 30, "size": {"mag": 5.4}, "sources": {"usgs": "y"}}
    small_near = {"kind": "EQ", "lon": 178.0, "lat": -38.0, "size": {"mag": 5.4}, "sources": {"usgs": "z"}}
    alert = {"kind": "EQ", "lon": 100, "lat": 30, "size": {"mag": 5.2, "alert": "yellow"}, "sources": {"usgs": "w"}}
    assert bigevents.passes(big, cfg) and bigevents.passes(small_near, cfg) and bigevents.passes(alert, cfg)
    assert not bigevents.passes(small_far, cfg)
    assert bigevents.passes({"kind": "TC", "size": {"gdacs": "red"}, "sources": {"gdacs": "TC1"}}, cfg)
    assert not bigevents.passes({"kind": "TC", "size": {"gdacs": "green"}, "sources": {"gdacs": "TC2"}}, cfg)
    monkeypatch.setattr(bigevents, "_now", lambda: NOW + timedelta(days=200))
    found, notes = bigevents.discover(365, cfg, fake_get)
    assert {c["sources"].get("usgs") for c in found} >= {"us7000t1bu", "us6000t7zq"}
    assert all(c["size"]["mag"] >= 6 or c["size"].get("alert") or (c["sources"].get("geonet") and c["size"]["mag"] >= 5) for c in found)


def test_open_merge_and_check(home):
    c = bigevents.parse_usgs({"features": [_fx("usgs_detail.json") | {"id": "us7000t1bu"}]})[0]
    ev, new = bigevents.open_event(c, "auto", NOW)
    assert new and ev["id"].startswith("2026-07-17-") and ev["country"] == "MEX" and ev["status"] == "open"
    same = dict(c, sources={"geonet": "gn1"})
    ev2, new2 = bigevents.open_event(same, "auto", NOW)
    assert not new2 and ev2["id"] == ev["id"] and ev2["sources"] == {"usgs": "us7000t1bu", "geonet": "gn1"}

    got = bigevents.check(ev["id"], rows=None, get=fake_get, now=NOW, with_pictures=False)
    off = got["now"]["official"]
    assert off["mag"] == 7.3 and off["alert"] == "yellow" and off["felt"] == 288
    pg = off["pager"]
    assert pg["deaths_likely"] == {"min": 10.0, "max": 100.0, "p": 0.396}
    assert pg["exposure"][0] == {"mmi": 7, "roman": "VII", "words": "very strong", "people": 70263}
    assert pg["cost_likely"]["min"] == 10.0
    assert off["shaking"]["features"] and off["shaking"]["features"][0]["properties"]["mmi"] == 3.0
    fc = off["aftershock_forecast"]
    assert [w["window"] for w in fc["windows"]] == ["1 Day", "1 Week", "1 Month", "1 Year"]
    assert off["aftershocks"][0]["mag"] == 5.1
    keys = [n["key"] for n in got["now"]["news"]]
    assert "news:a" in keys and "news:b" in keys and "news:c" not in keys and "news:d" not in keys
    # the event's own search: GDELT in other languages, Google News for regional outlets; the BBC item only once
    found = {n["headline"]: n for n in got["now"]["news"]}
    assert found["Sismo de magnitud 7.3 sacude Chiapas"]["lang"] == "Spanish"
    assert found["Quake damages homes in Tapachula"]["outlet"] == "Local Paper"
    assert sum(1 for n in got["now"]["news"] if n["url"] == "https://example.org/a") == 1
    assert got["now"]["changes"] == ["First check."]
    assert any("strong or worse" in s for s in got["now"]["so_what"])
    assert got["checks"] == 1 and got["next_check"] == bigevents._iso(NOW + timedelta(hours=1))
    assert (home / "events" / ev["id"] / "report.html").read_text(encoding="utf-8").count("very strong") == 1

    # a second check notes what changed
    NEWS.append({"key": "news:e", "source": "feeds", "outlet": "ABC", "date": "2026-07-17", "headline": "Aftershocks rattle Chiapas, Mexico",
                 "entities": ["MEX"]})
    try:
        got2 = bigevents.check(ev["id"], get=fake_get, now=NOW + timedelta(hours=2), with_pictures=False)
    finally:
        NEWS.pop()
    assert any("new news item" in c for c in got2["now"]["changes"]) and got2["new"] >= 1
    assert len(bigevents.check_list(ev["id"])) == 2
    assert bigevents.mark_seen(ev["id"])["new"] == 0


def test_timetable():
    t = datetime(2026, 1, 1, tzinfo=UTC)
    ev = {"time": bigevents._iso(t), "lon": 1, "checks": 1, "opened_by": "auto"}
    assert bigevents.next_after(ev, t + timedelta(hours=3))[0] == bigevents._iso(t + timedelta(hours=4))
    assert bigevents.next_after(ev, t + timedelta(days=2))[0] == bigevents._iso(t + timedelta(days=2, hours=6))
    assert bigevents.next_after(ev, t + timedelta(days=10))[0] == bigevents._iso(t + timedelta(days=11))
    assert bigevents.next_after(ev, t + timedelta(days=31)) == (None, "closed")
    assert bigevents.next_after({**ev, "opened_by": "backfill"}, t + timedelta(days=9)) == (None, "closed")
    assert bigevents.next_after({**ev, "opened_by": "backfill"}, t + timedelta(days=3))[1] == "open"
    assert bigevents.next_after({**ev, "lon": None}, t + timedelta(hours=1))[1] == "waiting"


def test_from_news_waits_then_finds(home, monkeypatch):
    calls = {"n": 0}

    def get(url, params=None, headers=None):
        calls["n"] += 1
        if url == bigevents.USGS_QUERY and params.get("orderby") == "magnitude" and calls["n"] == 1:
            return R({"features": []})
        return fake_get(url, params, headers)

    monkeypatch.setattr(bigevents, "_now", lambda: NOW)
    ev = bigevents.from_news("news:a", get=get, now=NOW)
    assert ev["status"] == "waiting" and ev["lon"] is None and ev["opened_by"] == "news"
    got = bigevents.check(ev["id"], get=fake_get, now=NOW + timedelta(minutes=30), with_pictures=False)
    assert got["status"] == "open" and got["sources"].get("usgs") and got["lon"] is not None
    assert bigevents.news_candidates(NEWS)[0]["key"] == "news:d"  # the Kenya flood is the one no event covers
    # an item the news store no longer holds (opened from the map's news panel) is read from what was sent
    given = {"headline": "Floods sweep Kenya's coast", "date": NOW.date().isoformat(), "entities": ["KEN"]}
    ev2 = bigevents.from_news("gone:1", get=get, now=NOW, given=given)
    assert ev2["kind"] == "FL" and ev2["words"]["countries"] == ["KEN"]


def test_run_due_backfills_once(home, monkeypatch):
    monkeypatch.setattr(bigevents, "_now", lambda: NOW + timedelta(days=5))
    cfg = {**bigevents.settings_of({}), "backfill_days": 400, "pictures": False}
    monkeypatch.setattr(bigevents, "settings_of", lambda s=None: cfg)
    out = bigevents.run_due(get=fake_get, now=NOW + timedelta(days=5), most=2)
    st = json.loads((home / "events" / "state.json").read_text())
    assert st["backfilled"] and len(out["checked"]) == 2
    rows = bigevents.index()
    assert len(rows) >= 2 and all(r["opened_by"] == "backfill" for r in rows)
    old = [r for r in rows if r["id"] in out["checked"]]
    assert all(r["status"] == "closed" for r in old if r["time"] < bigevents._iso(NOW - timedelta(days=3)))


def test_api(home, monkeypatch):
    from fastapi.testclient import TestClient

    from worldmodel_api.main import app

    c = bigevents.parse_usgs({"features": [_fx("usgs_detail.json") | {"id": "us7000t1bu"}]})[0]
    ev, _ = bigevents.open_event(c, "auto", NOW)
    bigevents.check(ev["id"], get=fake_get, now=NOW, with_pictures=False)
    client = TestClient(app)
    got = client.get("/api/v1/bigevents").json()
    assert [r["id"] for r in got["open"]] == [ev["id"]] and got["open"][0]["deaths_likely"]["max"] == 100.0
    one = client.get(f"/api/v1/bigevents/{ev['id']}").json()
    assert one["now"]["official"]["mag"] == 7.3 and one["kind_name"] == "Earthquake"
    stamp = client.get(f"/api/v1/bigevents/{ev['id']}/checks").json()["checks"][0]["stamp"]
    assert client.get(f"/api/v1/bigevents/{ev['id']}?at={stamp}").json()["at"] == stamp
    assert client.get("/api/v1/bigevents/../etc").status_code == 404
    assert client.get("/api/v1/bigevents/2026-01-01-nope").status_code == 404
    layer = client.get("/api/v1/bigevents/layer?days=3650").json()["features"]  # the map layer "Big events"
    assert [f["properties"]["id"] for f in layer] == [ev["id"]] and layer[0]["properties"]["live"] and layer[0]["properties"]["mag"] == 7.3
    assert client.post(f"/api/v1/bigevents/{ev['id']}/status", json={"status": "closed"}).json()["status"] == "closed"
    assert client.get("/api/v1/bigevents/layer?days=3650").json()["features"][0]["properties"]["live"] is False
    assert client.get("/api/v1/bigevents/new").json()["open"] == 0
    cmp_ = client.get(f"/api/v1/bigevents/compare?ids={ev['id']}").json()["rows"][0]
    assert cmp_["strong"] == 692837 and cmp_["official"]["mag"] == 7.3
    assert "very strong" in client.get(f"/api/v1/bigevents/{ev['id']}/report").text
