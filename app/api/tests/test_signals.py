"""Early warning signs: GPS jamming, military planes, internet outages and news, saved per country and day."""

import json
from datetime import UTC, date, datetime

import pytest

from worldmodel_api import gpsjam
from worldmodel_api import signals as G


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    G._last.clear()


def at(lon, lat):
    return ["EST"] if 20 < lon < 40 else ["NZL"]


def test_gps_days_are_saved_per_country_once_finished(tmp_path):
    folder = tmp_path / "gpsjam"
    folder.mkdir()
    q1, r1 = gpsjam.hex_of(25.0, 59.0)
    q2, r2 = gpsjam.hex_of(174.0, -41.0)
    cells = {f"{q1},{r1}": {"all": [f"a{i}" for i in range(30)], "bad": [f"a{i}" for i in range(12)]},
             f"{q2},{r2}": {"all": [f"b{i}" for i in range(25)], "bad": []},
             "0,0": {"all": ["c"], "bad": ["c"]}}  # too few planes
    for d in ("2026-12-06", "2026-12-07", "2026-12-08"):
        (folder / f"{d}.json").write_text(json.dumps(cells))
    con = G.connect()
    assert G.save_gps(con, folder, date(2026, 12, 8), at=at) == 2  # today is not finished
    assert G.save_gps(con, folder, date(2026, 12, 8), at=at) == 0
    con.commit()
    assert G.series("gps_jam_share", "EST", con=con) == [("2026-12-06", 40.0), ("2026-12-07", 40.0)]
    assert G.series("gps_jam_red", "EST", con=con)[0][1] == 1 and G.series("gps_jam_share", "NZL", con=con)[0][1] == 0.0


def test_military_plane_samples_average_over_the_day():
    con = G.connect()
    plane = lambda lon: {"geometry": {"coordinates": [lon, 0.0]}}
    G.mil_sample(con, [plane(25), plane(26), plane(170)], datetime(2026, 12, 8, 0, tzinfo=UTC), at=at)
    G.mil_sample(con, [], datetime(2026, 12, 8, 6, tzinfo=UTC), at=at)
    assert dict(G.series("mil_planes", "EST", con=con)) == {"2026-12-08": 1.0}
    assert dict(G.series("mil_planes", "NZL", con=con)) == {"2026-12-08": 0.5}


def test_outages_fill_the_days_they_cover_and_read_back_ninety_days_first():
    start = int(datetime(2026, 12, 1, 6, 10, tzinfo=UTC).timestamp())
    events = [{"location": "country/NZ", "start": start, "duration": 2 * 86400, "score": 99_999.0},
              # IODA's own sensors dropping out: the same minute in many countries
              *({"location": f"country/{c}", "start": start + 600, "duration": 2 * 86400, "score": 99_999.0}
                for c in ("AU", "FR", "US", "DE", "BT")),
              {"location": "asn/123", "start": start, "duration": 3600, "score": 5.0}]
    calls = []

    def fetch(a, b):
        calls.append((a, b))
        return events
    con = G.connect()
    n = G.save_outages(con, fetch, today=date(2026, 12, 8), iso3={"NZ": "NZL", "AU": "AUS"}, sleep=lambda s: None)
    assert n == 90 and calls[0][0] == date(2026, 9, 9) and calls[-1][1] == date(2026, 12, 7)
    got = dict(G.series("outage", "NZL", since="2026-11-30", con=con))
    assert got["2026-11-30"] == 0.0 and got["2026-12-01"] == pytest.approx(5.0) and got["2026-12-03"] == pytest.approx(5.0)
    assert not any(v for _, v in G.series("outage", "AUS", con=con))
    calls.clear()
    G.save_outages(con, fetch, today=date(2026, 12, 9), iso3={"NZ": "NZL"}, sleep=lambda s: None)
    assert calls == [(date(2026, 12, 6), date(2026, 12, 8))]  # the last three days read again


def test_news_items_count_per_country_and_summary_flags_a_jump():
    items = [{"date": f"2026-10-{d:02d}", "entities": ["FJI"]} for d in range(1, 31)]
    items += [{"date": "2026-12-05", "entities": ["FJI", "NZL"]} for _ in range(6)]
    items += [{"date": "2026-12-06", "entities": ["NZL"]}]
    con = G.connect()
    G.save_news(con, items, today=date(2026, 12, 8))
    con.commit()
    con.close()
    s = {r["signal"]: r for r in G.summary()["signals"]}
    news = s["news_items"]
    assert news["days"] == 32 and news["countries"] == 2
    assert [r["entity"] for r in news["rising"]] == ["FJI"] and s["outage"]["days"] == 0


def test_the_loop_stops_when_switched_off_and_notes_errors(monkeypatch):
    assert G.step({"warning_signals_save": False}) == {}
    monkeypatch.setattr(G, "_mil_planes", lambda: (_ for _ in ()).throw(RuntimeError("adsb.lol did not answer")))
    monkeypatch.setattr(G, "save_outages", lambda con: 0)
    monkeypatch.setattr(G, "save_gps", lambda con: 0)
    monkeypatch.setattr(G, "save_news", lambda con: 0)
    done = G.step({})
    assert set(done) == {"gps", "ioda", "news"} and "mil" in G.summary()["errors"]
