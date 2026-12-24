"""The Newsdesk link reads Newsdesk's summary package (from its address, else its file) and writes worldmodel's groups."""

import json

import httpx

from worldmodel_api import newsdesk

PKG = {
    "format": 1, "made_at": "2026-12-20T10:00:00+00:00", "api": "http://127.0.0.1:8020",
    "top_stories": [2, 1, 99],
    "stories": {
        "1": {"id": 1, "title": "Talks in Geneva", "outlets": 5, "languages": 3, "score": 61.5, "countries": ["UKR", "RUS"],
              "entities": ["group:EUU"], "market_moving": False, "link": "http://127.0.0.1:8020/story/1"},
        "2": {"id": 2, "title": "Rates held", "outlets": 9, "languages": 4, "score": 70.0, "countries": ["NZL"],
              "market_moving": True, "link": "http://127.0.0.1:8020/story/2", "new_field": "ignored"},
    },
    "countries": {"NZL": [2], "UKR": [1]},
    "entities": {"group:EUU": [1]},
}


def _fresh(monkeypatch):
    monkeypatch.setattr(newsdesk, "_cache", {"at": 0.0, "key": None, "pkg": None, "from": None, "error": None})


def _folder(tmp_path, pkg=PKG):
    out = tmp_path / "Newsdesk" / "var" / "out"
    out.mkdir(parents=True)
    (out / "summary.json").write_text(json.dumps(pkg), encoding="utf-8")
    return tmp_path / "Newsdesk"


def _no_answer(*a, **k):
    raise httpx.ConnectError("refused")


def test_reads_file_when_newsdesk_does_not_answer(tmp_path, monkeypatch):
    _fresh(monkeypatch)
    monkeypatch.setattr(newsdesk.httpx, "get", _no_answer)
    s = {"newsdesk_url": "http://127.0.0.1:8020", "newsdesk_folder": str(_folder(tmp_path))}
    got = newsdesk.top(s)
    assert got["ok"] and [x["id"] for x in got["stories"]] == [2, 1]  # unknown id 99 skipped
    assert got["stories"][0]["market_moving"] is True and "new_field" not in got["stories"][0]
    assert newsdesk.summary(s)["from"] == "file"


def test_links_follow_the_address_set_here(tmp_path, monkeypatch):
    _fresh(monkeypatch)

    class R:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return PKG

    monkeypatch.setattr(newsdesk.httpx, "get", lambda *a, **k: R())
    s = {"newsdesk_url": "http://192.168.1.5:8020", "newsdesk_folder": str(tmp_path / "none")}
    got = newsdesk.about(s, "NZL")
    assert got["stories"][0]["link"] == "http://192.168.1.5:8020/story/2" and got["home"] == "http://192.168.1.5:8020"
    assert [x["id"] for x in newsdesk.about(s, "EUU")["stories"]] == [1]  # groups through Newsdesk's entity tags
    assert newsdesk.about(s, "FJI")["stories"] == []


def test_missing_or_unknown_format_says_why(tmp_path, monkeypatch):
    _fresh(monkeypatch)
    monkeypatch.setattr(newsdesk.httpx, "get", _no_answer)
    got = newsdesk.top({"newsdesk_url": "http://127.0.0.1:8020", "newsdesk_folder": str(tmp_path / "none")})
    assert not got["ok"] and "not running" in got["error"]
    _fresh(monkeypatch)
    base = _folder(tmp_path, {**PKG, "format": 7})
    got = newsdesk.top({"newsdesk_url": "", "newsdesk_folder": str(base)})
    assert not got["ok"] and got["stories"] == []


def test_default_folder_is_beside_worldmodel(tmp_path):
    root = tmp_path / "worldmodel" / "var"
    root.mkdir(parents=True)
    assert newsdesk.folder({}, root) == (tmp_path / "Newsdesk").resolve()


def test_names_written_only_when_changed(tmp_path):
    base = tmp_path / "Newsdesk"
    s = {"newsdesk_folder": str(base)}
    groups = [("EUU", "European Union", "EU", "European Union|EU27"), ("NATO", "North Atlantic Treaty Organization", "NATO", "")]
    assert newsdesk.write_names(s, groups) == "no Newsdesk folder"
    (base / "var").mkdir(parents=True)
    assert newsdesk.write_names(s, groups) == "written"
    got = json.loads((base / "var" / "in" / "names.json").read_text(encoding="utf-8"))
    eu = got["entities"][0]
    assert eu["id"] == "group:EUU" and eu["kind"] == "group" and eu["names"]["*"] == ["EU", "EU27"]
    assert newsdesk.write_names(s, groups) == "unchanged"


def test_map_stories_placed_on_a_town_its_events_name(tmp_path, monkeypatch):
    from worldmodel_api.routes import newsdesk as route
    _fresh(monkeypatch)
    monkeypatch.setattr(newsdesk.httpx, "get", _no_answer)
    pkg = json.loads(json.dumps(PKG))
    pkg["stories"]["1"]["events"] = [{"what": "Drone strike on a power station", "place": "near Kharkiv, Ukraine",
                                      "day": "2026-12-19", "kind": "attack", "countries": ["UKR"], "reports": 6}]
    pkg["stories"]["3"] = {"id": 3, "title": "Floods hit Auckland suburbs", "outlets": 3, "score": 40.0, "countries": ["NZL"]}
    pkg["stories"]["4"] = {"id": 4, "title": "One outlet only", "outlets": 1, "score": 90.0, "countries": ["NZL"]}
    s = {"newsdesk_url": "", "newsdesk_folder": str(_folder(tmp_path, pkg))}
    towns = {"UKR": [("Kyiv", "Kyiv", 50.45, 30.52, 2.9e6), ("Kharkiv", "Kharkiv", 49.99, 36.23, 1.4e6)],
             "NZL": [("Auckland", "Auckland", -36.85, 174.76, 1.6e6)]}
    monkeypatch.setattr(route, "_towns", lambda cs: {c: towns[c] for c in cs if c in towns})
    got = newsdesk.map_stories(s, route.locator(list(pkg["stories"].values())))
    by = {x["id"]: x for x in got["stories"]}
    assert [x["id"] for x in got["stories"]] == [2, 1, 3]                       # by score; 1-outlet story left out
    assert by[1]["at"]["how"] == "town" and by[1]["at"]["name"] == "Kharkiv" and by[1]["events"][0]["kind"] == "attack"
    assert by[3]["at"]["how"] == "city" and by[3]["at"]["name"] == "Auckland"   # a big city named in the headline
    assert by[2]["at"] == {"name": None, "lat": None, "lon": None, "how": "country", "country": "NZL", "said": None}
    assert got["countries"]["NZL"] == ["2"]


def test_clean_place():
    from worldmodel_api.routes.newsdesk import _clean_place
    assert _clean_place("near Gaza City") == ["gaza city"]
    assert _clean_place("Kharkiv, Ukraine") == ["kharkiv", "ukraine", "kharkiv, ukraine"]


# ----------------------------------------------------------------------------- week, war updates, forecasts
WEEK = {"week": "2026-W51", "from": "2026-12-14", "to": "2026-12-20", "made_at": "2026-12-21T01:00:00+00:00",
        "totals": {"articles": 20000, "outlets": 60, "languages": 14, "stories": 900, "storylines": 40},
        "top": [{"id": 5, "title": "Quake in China", "outlets": 30, "countries": ["CHN"], "link": "http://127.0.0.1:8020/story/5"}],
        "rising": [{"id": 3, "title": "Sudan", "this_week": 40, "last_week": 10}], "quiet": [{"id": 4, "title": "Haiti"}],
        "ai": {"overview": "A busy week.", "points": ["One", "Two"], "model": "qwen"}, "link": "http://127.0.0.1:8020/week/2026-W51"}
UPDATES = [
    {"id": 1, "at": "2026-12-21T04:00:00Z", "channel": "Front news", "text": "Drone strike on Kharkiv", "original": "Удар дрона",
     "language": "uk", "countries": ["UKR", "RUS"], "kind": "escalation", "url": "https://t.me/x/1"},
    {"id": 2, "at": "2026-12-21T03:00:00Z", "channel": "Gaza now", "text": "Talks resume", "original": None, "language": "en",
     "countries": ["ISR", "PSE"], "kind": "calming", "url": "https://t.me/y/2"},
    {"id": 3, "at": "2026-12-21T02:00:00Z", "channel": "X", "text": "untranslated", "countries": ["UKR"], "kind": "waiting", "url": None},
]
FORECASTS = {"7": {"id": 7, "title": "Fighting in Sudan", "countries": ["SDN"], "made_at": "2026-12-15T00:00:00+00:00",
                   "as_of": "2026-12-14", "cell": "rising/high", "method": "gdelt-base-v1", "link": "http://127.0.0.1:8020/storyline/7",
                   "chances": {"escalate_30": {"chance": 0.42, "base": 0.3, "cases": 800},
                               "calm_90": {"chance": 0.2, "base": 0.25, "cases": 700}}}}


def _with(tmp_path, monkeypatch, **extra):
    _fresh(monkeypatch)
    monkeypatch.setattr(newsdesk.httpx, "get", _no_answer)
    return {"newsdesk_url": "", "newsdesk_folder": str(_folder(tmp_path, {**PKG, **extra}))}


def test_week_from_the_summary(tmp_path, monkeypatch):
    s = _with(tmp_path, monkeypatch, week=WEEK)
    got = newsdesk.week(s, "2026-W51")
    assert got["ai"]["points"] == ["One", "Two"] and got["top"][0]["link"] == "http://127.0.0.1:8020/story/5"
    assert got["rising"][0]["link"] == "http://127.0.0.1:8020/storyline/3"
    assert newsdesk.week(s, "2026-W40") is None  # another week and no address to ask
    assert newsdesk.week({**s, "newsdesk_week": False}, "2026-W51") is None


def test_week_asked_of_newsdesk_for_another_week(tmp_path, monkeypatch):
    _fresh(monkeypatch)

    class R:
        def __init__(self, body, code=200): self.body, self.status_code = body, code
        def raise_for_status(self): pass
        def json(self): return self.body

    def get(url, **k):
        if url.endswith("/summary"):
            return R({**PKG, "week": WEEK})
        assert url.endswith("/api/week") and k["params"] == {"week": "2026-W50"}
        return R({**WEEK, "week": "2026-W50", "link": None, "ai": None})

    monkeypatch.setattr(newsdesk.httpx, "get", get)
    s = {"newsdesk_url": "http://192.168.1.5:8020", "newsdesk_folder": str(tmp_path / "none")}
    got = newsdesk.week(s, "2026-W50")
    assert got["week"] == "2026-W50" and got["ai"] is None and got["link"] == "http://192.168.1.5:8020/week/2026-W50"
    assert got["top"][0]["link"] == "http://192.168.1.5:8020/story/5"


def test_war_updates_by_country(tmp_path, monkeypatch):
    s = _with(tmp_path, monkeypatch, war_updates=UPDATES)
    got = newsdesk.war_updates(s)
    assert [u["id"] for u in got["updates"]] == [1, 2]  # waiting posts left out
    assert [u["id"] for u in newsdesk.war_updates(s, ["pse"])["updates"]] == [2]
    assert newsdesk.war_updates({**s, "newsdesk_war_updates": False})["off"]


def test_forecasts_kept_and_scored_as_calls(tmp_path, monkeypatch):
    from datetime import date

    from worldmodel_api import calls, userdata

    s = _with(tmp_path, monkeypatch, forecasts=FORECASTS)
    monkeypatch.setattr(newsdesk, "_tried", {"at": None})
    root = tmp_path / "data"
    assert newsdesk.sync_forecasts(s, root) == "written"
    assert newsdesk.sync_forecasts(s, root) == "unchanged"
    kept = newsdesk.forecast_set(root)
    assert kept["open"][0]["link"] == "http://127.0.0.1:8020/storyline/7"
    kept["settled"] = [{"storyline": 7, "title": "Fighting in Sudan", "countries": ["SDN"], "made_at": "2026-12-15T00:00:00+00:00",
                        "horizon_days": 30, "kind": "escalate", "chance": 0.42, "base": 0.3, "cases": 800, "outcome": 1},
                       {"storyline": 7, "title": "Fighting in Sudan", "countries": ["SDN"], "made_at": "2026-10-01T00:00:00+00:00",
                        "horizon_days": 90, "kind": "end", "chance": 0.1, "base": 0.12, "cases": 90, "outcome": 0}]
    kept["backtest"] = {"escalate_30": {"cases": 5000, "skill": 0.08}, "calm_90": {"cases": 3000, "skill": 0.0}}
    monkeypatch.setattr(userdata, "settings", lambda: {})
    cs = calls.newsdesk_calls(["NZL"], date(2026, 12, 21), kept)
    assert len(cs) == 3  # the scored escalate_30 is not listed twice
    done = {c["measure"]: c for c in cs}
    assert done["escalate_30"]["actual"] is True and done["escalate_30"]["beat_usual"] is True  # 42% beat the 30% base rate
    assert done["calm_90"]["due"] == "2027-03-15" and done["end_90"]["result"] == "right"
    assert done["calm_90"]["href"] == "http://127.0.0.1:8020/storyline/7" and done["calm_90"]["usual"] == 0.25
    g = calls.grades(cs)["newsdesk"]
    assert g["from"] == "back-test" and g["n"] == 8000 and g["key"] == "mixed"


HIGHLIGHTS = {"from": "2026-12-19T10:00:00+00:00", "to": "2026-12-20T10:00:00+00:00", "home": "NZL", "items": [
    {"kind": "signs", "name": "Early signs", "what": "Port strike: early signs 6 days before it broke", "link": "http://127.0.0.1:8020/story/9",
     "countries": ["MLI"]},
    {"kind": "under", "name": "Under-covered", "what": "Sudan: 18% of the harm, 2% of the news", "link": "http://127.0.0.1:8020/figures",
     "countries": ["SDN"]},
    {"kind": "nonsense", "what": "left out"}],
    "under_covered": [{"country": "SDN", "ratio": 0.12, "harm": 18.0, "news": 2.1}, {"country": "UKR", "ratio": "x"}]}
UPCOMING = [{"day": "2026-12-24", "day_to": "2026-12-26", "what": "Ceasefire deadline", "kind": "deadline", "approx": False,
             "outlets": 4, "countries": ["UKR", "RUS"], "link": "http://127.0.0.1:8020/story/1"},
            {"day": "2026-12-30", "what": "Election", "kind": "scheduled", "countries": ["NZL"]},
            {"day": "2026-12-30", "what": "Odd", "kind": "rumour"}]
ALERTS = [{"storyline_id": 3, "title": "Red Sea shipping", "kind": "jump", "what": "4x its usual day", "at": "2026-12-20T09:00:00+00:00",
           "link": "http://127.0.0.1:8020/storyline/3"}]


def test_highlights_and_under_covered(tmp_path, monkeypatch):
    s = _with(tmp_path, monkeypatch, highlights=HIGHLIGHTS)
    got = newsdesk.highlights({**s, "newsdesk_url": "http://192.168.1.5:8020"})
    assert [i["kind"] for i in got["items"]] == ["signs", "under"]
    assert got["items"][0]["link"] == "http://192.168.1.5:8020/story/9"
    assert got["under_covered"] == [{"country": "SDN", "ratio": 0.12, "harm": 18.0, "news": 2.1}]
    assert [i["kind"] for i in newsdesk.highlights(s, "sdn")["items"]] == ["under"]
    assert newsdesk.highlights({**s, "newsdesk_highlights": False})["off"]


def test_highlights_from_an_older_newsdesk_say_so(tmp_path, monkeypatch):
    got = newsdesk.highlights(_with(tmp_path, monkeypatch))
    assert got["ok"] and not got["items"] and "update.bat" in got["error"]


def test_coming_up_and_alerts(tmp_path, monkeypatch):
    s = _with(tmp_path, monkeypatch, upcoming=UPCOMING, alerts=ALERTS)
    got = newsdesk.coming_up(s)
    assert [i["what"] for i in got["items"]] == ["Ceasefire deadline", "Election"]
    assert got["items"][1]["day_to"] == "2026-12-30" and got["items"][0]["outlets"] == 4
    assert got["alerts"][0]["title"] == "Red Sea shipping"
    one = newsdesk.coming_up(s, "NZL")
    assert [i["what"] for i in one["items"]] == ["Election"] and one["alerts"] == []
    assert newsdesk.coming_up({**s, "newsdesk_upcoming": False})["off"]


def test_week_carries_what_newsdesk_found(tmp_path, monkeypatch):
    found = {"kinds": [{"kind": "signs", "name": "Early signs", "count": 2, "lines": ["a", "b", "c", "d"]}], "card": {}}
    got = newsdesk.week(_with(tmp_path, monkeypatch, week={**WEEK, "found": found}), "2026-W51")
    assert got["found"] == [{"kind": "signs", "name": "Early signs", "count": 2, "lines": ["a", "b", "c"]}]
    short = [{"kind": "link", "name": "New link", "count": 1, "lines": ["x"]}]   # the summary's short week: already a list
    _fresh(monkeypatch)
    assert newsdesk.week(_with(tmp_path / "b", monkeypatch, week={**WEEK, "found": short}), "2026-W51")["found"][0]["kind"] == "link"


def test_people_of_a_country(tmp_path, monkeypatch):
    s = _with(tmp_path, monkeypatch, people={"MLI": [{"id": "person:Q2", "kind": "person", "name": "Jane Example",
                                                      "who": "Malian politician", "articles": 30,
                                                      "link": "http://127.0.0.1:8020/who/person:Q2"}, {"bad": 1}]})
    got = newsdesk.people({**s, "newsdesk_url": "http://192.168.1.5:8020"}, "mli")
    assert [p["name"] for p in got["people"]] == ["Jane Example"] and got["people"][0]["link"] == "http://192.168.1.5:8020/who/person:Q2"
    assert newsdesk.people(s, "NZL")["people"] == [] and newsdesk.people({**s, "newsdesk_on": False}, "MLI")["off"]


def test_a_jump_is_told_in_articles_not_in_times():
    from worldmodel_api import newsdesk
    assert newsdesk.alert_words("jumped to 110.0x its usual day (110 articles in 24 h)") == "110 articles in 24 hours, against 1 or none on a usual day"
    assert newsdesk.alert_words("jumped to 4.0x its usual day (48 articles in 24 h)") == "48 articles in 24 hours, against 12 on a usual day"
    assert newsdesk.alert_words("turned much worse: share of bad news 20% -> 45% this week") == "turned much worse: share of bad news 20% to 45% this week"
