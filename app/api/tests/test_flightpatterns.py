"""Worked-out timetables: regular services from flights seen, the slow learner and its extra asks."""

import json
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from worldmodel_api import flightlists, flightpatterns

SH = ZoneInfo("Asia/Shanghai")


def feat(icao, iata, name, country, lon, lat, size="large"):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"icao": icao, "iata": iata, "name": name, "city": name, "country": country, "size": size}}


AIRPORTS = {"type": "FeatureCollection", "features": [
    feat("ZBAA", "PEK", "Beijing Capital", "CHN", 116.6, 40.08),
    feat("ZSSS", "SHA", "Shanghai Hongqiao", "CHN", 121.34, 31.2),
    feat("ZLXN", "XNN", "Xining", "CHN", 102.04, 36.53, "medium"),
    feat("NZAA", "AKL", "Auckland", "NZL", 174.79, -37.01),
    feat("NZWN", "WLG", "Wellington", "NZL", 174.81, -41.33)]}


def q(sql, params):
    return [{"geojson": json.dumps(AIRPORTS)}] if params and params[0] == "airports" else []


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    from worldmodel_api import journeys

    journeys._index.pop("airports_by_icao", None)
    flightlists._route_cache.clear()
    flightlists._day_cache.clear()
    flightpatterns._tz_cache.clear()
    flightpatterns._other_cache.clear()
    monkeypatch.setattr(flightlists, "_type_of", lambda: None)
    monkeypatch.setattr(flightlists, "ASK_GAP", 0)
    return tmp_path


def at(day: str, hh: int, mm: int, tz=SH) -> int:
    y, m, d = (int(x) for x in day.split("-"))
    return int(datetime(y, m, d, hh, mm, tzinfo=tz).timestamp())


def days_from(start: str, n: int) -> list[str]:
    d0 = datetime.fromisoformat(start).date()
    return [(d0 + timedelta(days=i)).isoformat() for i in range(n)]


def row(icao, cs, dep, arr, t, mins=130, kind=None):
    return [icao, cs, dep, arr, t, t + mins * 60, kind]


def week_of_rows(start="2026-11-02", n=28):
    """Four weeks at Beijing: CA1501 to Hongqiao on weekdays about 08:05; MU5101 every day 21:30;
    CZ3101 seen twice at different times (not a service); CA1199 only the first two weeks."""
    rows = []
    for i, d in enumerate(days_from(start, n)):
        wd = datetime.fromisoformat(d).weekday()
        if wd < 5:
            rows.append(row(f"78{i:04x}", "CCA1501", "ZBAA", "ZSSS", at(d, 8, 5 + (i % 3) - 1), kind="A321"))
        rows.append(row(f"79{i:04x}", "CES5101", "ZSSS", "ZBAA", at(d, 21, 30 + (i % 5)), kind="A333"))
        if i < 14:
            rows.append(row(f"7a{i:04x}", "CCA1199", "ZBAA", "ZLXN", at(d, 13, 0), kind="A320"))
    rows.append(row("7b0001", "CSN3101", "ZBAA", "ZSSS", at(start, 6, 0)))
    rows.append(row("7b0002", "CSN3101", "ZBAA", "ZSSS", at(days_from(start, 3)[-1], 17, 0)))
    rows.append(row("7b0003", "B1234", "ZBAA", None, at(start, 10, 0)))  # not an airline: left out
    return rows


def test_services_weekdays_time_seats_and_sureness():
    aps = flightlists._airports(q)
    got = flightpatterns.services(week_of_rows(), "ZBAA", SH, "out", aps)
    by = {s["callsign"]: s for s in got["services"]}
    ca = by["CCA1501"]
    assert ca["flight"] == "CA1501" and ca["airline"] == "Air China" and ca["other"] == "ZSSS"
    assert ca["time"] == "08:05" and ca["spread_min"] <= 1
    assert ca["days"] == [True] * 5 + [False] * 2 and not ca["irregular"] and ca["per_week"] == 5
    assert ca["confidence"] == "high" and ca["type"] == "A321" and ca["seats"] == 200 and ca["seats_week"] == 1000
    assert ca["intl"] is False and ca["duration_min"] == 130
    stopped = by["CCA1199"]
    assert stopped["status"] == "not seen lately" and stopped["confidence"] == "medium"
    assert "CSN3101" not in by and got["once"] >= 1  # two days 11 hours apart: not the same service
    assert got["covered_days"] == 28
    inbound = {s["callsign"]: s for s in flightpatterns.services(week_of_rows(), "ZBAA", SH, "in", aps)["services"]}
    mu = inbound["CES5101"]
    assert mu["days"] == [True] * 7 and mu["flight"] == "MU5101" and mu["time"].startswith("23:4")  # landed 130 min later
    sm = flightpatterns.summary(got)
    assert sm["services"] == 2 and sm["high"] == 1 and sm["seats_per_day"] == round((1000 + 7 * 170) / 7)  # the stopped A320 still counts (medium)


def test_usual_time_across_midnight():
    usual, spread, _ = flightpatterns._circular([23 * 60 + 55, 5, 23 * 60 + 58, 2])
    assert usual in (0, 1439, 1) and spread <= 5


def test_new_service_and_unsure():
    rows = week_of_rows(n=35)
    for d in days_from("2026-12-01", 6):  # starts in the last week
        rows.append(row("7c0001", "CCA8888", "ZBAA", "ZSSS", at(d, 10, 0)))
    for d, h, m in (("2026-11-03", 12, 0), ("2026-11-12", 13, 10), ("2026-11-27", 11, 5)):  # wanders, seen rarely
        rows.append(row("7c0002", "CCA7777", "ZBAA", "ZSSS", at(d, h, m)))
    by = {s["callsign"]: s for s in flightpatterns.services(rows, "ZBAA", SH, "out", flightlists._airports(q))["services"]}
    assert by["CCA8888"]["status"] == "new"
    assert by["CCA7777"]["confidence"] == "low"


def seed_routes(days, extra_cn=True):
    for d in days:
        rows = [["c81e05", "ANZ401", "NZWN", "NZAA", at(d, 7, 0, ZoneInfo("Pacific/Auckland")), at(d, 8, 0, ZoneInfo("Pacific/Auckland"))]]
        if extra_cn:
            rows.append(["780001", "CCA1501", "ZBAA", "ZSSS", at(d, 8, 5), at(d, 10, 15)])
        flightlists.save_day(d, rows)


class Resp:
    def __init__(self, code, body=None, left=None):
        self.status_code, self._body = code, body
        self.headers = {"X-Rate-Limit-Remaining": str(left)} if left is not None else {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)

    def json(self):
        return self._body


class Client:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def get(self, url, headers=None, params=None):
        self.asked.append((url.rsplit("/", 1)[-1], params))
        return self.answer(url, params)


def xining(url, params):
    """Xining's departures: CZ6871 to Beijing at 07:10 local every day."""
    if url.endswith("departure") and params["airport"] == "ZLXN":
        d = datetime.fromtimestamp(params["begin"], UTC).date().isoformat()
        t = at(d, 7, 10)
        return Resp(200, [{"icao24": "780777", "callsign": "CSN6871 ", "estDepartureAirport": "ZLXN",
                           "estArrivalAirport": "ZBAA", "firstSeen": t, "lastSeen": t + 7200}], left=3500)
    return Resp(404, left=3500)


def test_learner_round_budget_fold_and_growth(monkeypatch):
    from worldmodel_api import airbusy

    monkeypatch.setattr(airbusy, "airports", lambda q, s=None: [{"icao": "ZBAA"}])  # Beijing's departures come with long flights
    now = at("2026-12-01", 20, 0, UTC)
    seed_routes(days_from("2026-11-17", 14))
    lr = flightpatterns.Learner()
    lr.q = q
    flightlists.COLLECTOR.remaining = None
    s = {"inferred_countries": "CHN", "inferred_asks_day": 9, "routes_keep_days": 730}
    c = Client(xining)
    st = lr.round(s, client=c, now=now)
    assert len(c.asked) == 9 and st["asks_today"] == 9 and not st["error"]
    # Beijing (large, its departures skipped) and Hongqiao first, then Xining: a week of each before moving on
    first = [(k, p["airport"]) for k, p in c.asked]
    assert first[:7] == [("arrival", "ZBAA")] * 7
    assert ("departure", "ZBAA") not in first and first[7] == ("departure", "ZSSS")
    assert flightlists.COLLECTOR.remaining == 3500
    # the same day: the day's asks are used up, nothing more asked
    c2 = Client(xining)
    lr.round(s, client=c2, now=now + 3600)
    assert c2.asked == []
    # the next day: carries on where it left off and reaches Xining
    s["inferred_asks_day"] = 40
    c3 = Client(xining)
    st = lr.round(s, client=c3, now=now + 86400)
    assert any(p["airport"] == "ZLXN" for _, p in c3.asked)
    tables = json.loads((flightpatterns.root() / "timetables.json").read_text())
    assert tables["ZBAA"]["services"] >= 1 and "NZAA" not in tables  # only learned countries
    assert st["services"] >= 1 and len(st["growth"]) == 2 and st["countries"] == ["CHN"]
    tt = flightpatterns.timetable(q, "XNN", "out", s=s)
    assert tt["learned"] and tt["icao"] == "ZLXN" and tt["asked_days"] >= 1
    assert tt["services"] and tt["services"][0]["flight"] == "CZ6871" and tt["services"][0]["time"] == "07:10"
    assert tt["tz"] == "Asia/Shanghai"
    assert flightpatterns.card_summary("ZBAA")["services"] >= 1


def test_waits_while_allowance_low_or_collector_busy(monkeypatch):
    lr = flightpatterns.Learner()
    lr.q = q
    c = Client(xining)
    flightlists.COLLECTOR.remaining = 500
    msg = lr.ask_more(c, {"inferred_asks_day": 50}, at("2026-12-01", 20, 0, UTC))
    assert "allowance" in msg and c.asked == []
    flightlists.COLLECTOR.remaining = None
    monkeypatch.setattr(flightlists.COLLECTOR, "busy", True)
    assert "busy" in lr.ask_more(c, {"inferred_asks_day": 50}, at("2026-12-01", 20, 0, UTC))
    assert lr.ask_more(c, {"inferred_asks_day": 0}, 0) is None and c.asked == []


def test_refusal_keeps_what_was_asked():
    lr = flightpatterns.Learner()
    lr.q = q
    flightlists.COLLECTOR.remaining = None
    n = {"i": 0}

    def answer(url, params):
        n["i"] += 1
        return Resp(429) if n["i"] == 3 else Resp(404)

    msg = lr.ask_more(Client(answer), {"inferred_asks_day": 50, "routes_long_flights": False}, at("2026-12-01", 20, 0, UTC))
    assert "refused" in msg
    asked = [k for p in (flightpatterns.root() / "extra").glob("*.json.gz") for k in flightpatterns._read_gz(p, {})["asked"]]
    assert len(asked) == 2


def test_other_airports_worked_out_from_saved_days():
    for d in days_from("2026-11-17", 10):
        flightlists.save_day(d, [["c81e05", "ANZ401", "NZWN", "NZAA", at(d, 7, 0, ZoneInfo("Pacific/Auckland")),
                                  at(d, 8, 0, ZoneInfo("Pacific/Auckland"))]])
    tt = flightpatterns.timetable(q, "WLG", "out", s={"inferred_countries": "CHN"})
    assert not tt["learned"] and tt["services"][0]["flight"] == "NZ401" and tt["services"][0]["time"] == "07:00"
    assert tt["tz"] == "Pacific/Auckland"
    empty = flightpatterns.timetable(q, "XNN", "out", s={"inferred_countries": "CHN"})
    assert empty["services"] == [] and empty["note"]


def test_tidy_keeps_learned_days_after_routes_days_go():
    lr = flightpatterns.Learner()
    lr.q = q
    seed_routes(["2026-11-20"])
    s = {"inferred_countries": "CHN"}
    lr.fold(s)
    assert flightpatterns.rows_for("ZBAA") and flightpatterns.rows_for("NZAA") == []
    flightlists.day_path("2026-11-20").unlink()
    flightlists.routes_path("2026-11-20").unlink()
    lr.fold(s)
    assert flightpatterns.rows_for("ZBAA")
