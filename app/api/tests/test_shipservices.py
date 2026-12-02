"""Liner services learned from port calls, and gaps filled with estimates (shipservices.py). Test data only."""

import time

from worldmodel_api import shipservices as sv

DAY = 86400
NOW = 1_780_000_000.0
PORTS = {"NZTRG": ("Tauranga", "New Zealand", 176.18, -37.64), "NZAKL": ("Auckland", "New Zealand", 174.78, -36.84),
         "AUSYD": ("Sydney", "Australia", 151.2, -33.86), "AUMEL": ("Melbourne", "Australia", 144.92, -37.84)}
LOOP = ["NZTRG", "NZAKL", "AUSYD", "AUMEL"]
SAIL = {"NZTRG": 1.0, "NZAKL": 3.5, "AUSYD": 1.5, "AUMEL": 4.5}  # days to the next port


def _port(pid):
    name, country, _lon, _lat = PORTS[pid]
    return {"name": name, "country": country, "locode": f"{pid[:2]} {pid[2:]}"}


def _calls(offset_days: float, days: float = 120, miss=lambda k, pid: False) -> list[dict]:
    """A ship going round LOOP (a day in each port) for `days`, minus the calls `miss` drops."""
    out, t, k = [], NOW - days * DAY + offset_days * DAY, 0
    while t < NOW - DAY:
        pid = LOOP[k % len(LOOP)]
        if not miss(k, pid):
            out.append({"port": _port(pid), "arrived": int(t), "left": int(t + DAY), "last": int(t + DAY)})
        t += DAY + SAIL[pid] * DAY
        k += 1
    return out


def _xy(p):
    pid = p["locode"].replace(" ", "")
    return {"lon": PORTS[pid][2], "lat": PORTS[pid][3]}


def test_visits_join_anchorage_and_drop_short_stops():
    got = sv.visits([["A", 0, 3600], ["B", DAY, 2 * DAY], ["B", 2 * DAY + 3600, 3 * DAY], ["C", 5 * DAY, None]])
    assert got == [["B", DAY, 3 * DAY], ["C", 5 * DAY, None]]


def test_find_loop_reads_rotation_and_hub_twice():
    assert sv.find_loop(["A", "B", "C"] * 3)["ports"] == ["A", "B", "C"]
    lp = sv.find_loop(["A", "B", "C", "B"] * 3 + ["A"])  # a pendulum: B twice a round
    assert lp and lp["ports"] == ["B", "C", "B", "A"] and lp["rounds"] >= 2
    assert sv.find_loop(["A", "B", "C", "A", "B"]) is None  # each leg once: not yet
    assert sv.find_loop(["A", "B", "C", "D", "E", "F", "G"]) is None


def test_learn_groups_ships_and_adds_up():
    book = sv.ServiceBook(__import__("pathlib").Path("/nonexistent-dir-for-test"))
    calls = {1: _calls(0), 2: _calls(7), 3: _calls(3, miss=lambda k, pid: pid == "AUSYD" and k % 8 == 6)}
    calls[9] = [{"port": _port("NZAKL"), "arrived": int(NOW - 10 * DAY), "left": int(NOW - 9 * DAY)}]  # too few calls
    assert book.take_calls(calls, _xy) > 30
    assert book.take_calls(calls, _xy) == 0  # the same calls again: nothing new
    got = book.learn({1: {"name": "MAERSK ONE"}, 2: {"name": "MAERSK TWO"}, 3: {"name": "CMA CGM THREE", "imo": 123}},
                     {"123": {"service": "Southern Star"}}, now=NOW)
    assert got["loops"] == 3 and got["services"] == 1
    (s,) = book.services.values()
    assert s["ports"] == ["AUMEL", "NZTRG", "NZAKL", "AUSYD"] and s["ships"] == [1, 2, 3]
    assert s["name"] == "Southern Star" and s["lines"][0] == "Maersk"
    assert s["round_days"] == 14.5 and s["stay_h"]["NZAKL"] == 24 and s["leg_days"]["NZAKL>AUSYD"] == 3.5
    assert s["often"] == "about every 5 days" and s["grade"] == "Strong" and s["active"]
    # the id stays when learned again, and a service no ship sails any more is kept, not seen lately
    sid = s["id"]
    book.learn({}, {}, now=NOW)
    assert list(book.services) == [sid]
    book.log = {}
    book.learn({}, {}, now=NOW)
    assert book.services[sid]["active"] is False


def _book():
    book = sv.ServiceBook(__import__("pathlib").Path("/nonexistent-dir-for-test"))
    book.take_calls({1: _calls(0), 2: _calls(7), 3: _calls(3, miss=lambda k, pid: pid == "AUSYD" and k % 8 == 6)}, _xy)
    book.learn({1: {"name": "ONE"}, 2: {"name": "TWO"}, 3: {"name": "THREE"}}, {}, now=NOW)
    return book


def test_missed_calls_and_next_calls_are_estimates():
    book = _book()
    missed = book.missed_calls(3)
    assert missed and {m["port"] for m in missed} == {"AUSYD"} and all(m["estimated"] and 0 < m["chance"] <= 1 for m in missed)
    one = missed[0]
    assert one["gap"][0] < one["arrived"] < one["left"] < one["gap"][1]
    assert book.missed_calls(1) == []  # heard everywhere
    nx = book.next_calls(1, now=NOW)
    assert len([c for c in nx["calls"] if not c["passed"]]) == 4 and nx["calls"][0]["port"] == LOOP[(LOOP.index(nx["from"]["port"]) + 1) % 4]
    assert nx["calls"][0]["chance"] > nx["calls"][-1]["chance"] and all(c["chance"] <= 0.9 for c in nx["calls"] + missed)
    later = book.next_calls(1, now=NOW + 8 * DAY)["calls"]
    assert later[0]["passed"] and len([c for c in later if not c["passed"]]) == 4
    assert book.next_calls(1, now=NOW + 60 * DAY)["calls"] == []  # gone longer than a round trip
    assert book.next_calls(99, now=NOW)["calls"] == []
    port = book.at_port("AUSYD", now=NOW)
    assert port["services"][0]["stay_h"] == 24 and port["missed"] and all(c["port"] == "AUSYD" for c in port["coming"])


def test_gap_paths_go_through_missed_port():
    book = _book()
    m = book.missed_calls(3)[0]
    a, b = m["gap"]
    mel, akl = PORTS["NZAKL"], PORTS["AUMEL"]
    pts = [(a - 3600, akl[2], akl[3], 0), (b + 3600, mel[2], mel[3], 0)]
    got = sv.gap_paths(pts, [m], book.ports, sea_path=None)
    assert len(got) == 1 and got[0]["via"][0]["name"] == "Sydney" and [151.2, -33.86] in got[0]["coords"]
    assert sv.gap_paths([(0, 174.0, -36.0), (3600, 174.0, -36.0)], [], {}) == []  # no gap


def test_save_and_load(tmp_path):
    book = _book()
    book.file = tmp_path / "services.json"
    book.save()
    again = sv.ServiceBook(tmp_path)
    assert again.services.keys() == book.services.keys() and again.ships[1]["service"] == book.ships[1]["service"]
    book.forget_old(30, now=NOW)
    assert all(c[1] >= NOW - 31 * DAY for v in book.log.values() for c in v)


def test_api(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from worldmodel_api import live, main
    from worldmodel_api.shipstore import ShipStore

    ships = live.Ships(store=ShipStore(tmp_path / "ships"), settings=lambda: {"ship_schedules": True, "ship_services": True})
    ships.store.note(1, name="ONE", kind=70, now=time.time())
    ships._services = _book()
    monkeypatch.setattr(live, "SHIPS", ships)
    c = TestClient(main.app)
    t = c.get("/api/v1/live/services").json()
    assert len(t["services"]) == 1 and t["services"][0]["ports"][0]["name"] == "Melbourne" and t["ships_logged"] == 3
    sid = t["services"][0]["id"]
    assert c.get("/api/v1/live/services?grade=Strong").json()["services"]
    assert c.get("/api/v1/live/services?q=nowhere").json()["services"] == []
    one = c.get(f"/api/v1/live/services/{sid}").json()
    assert len(one["lines"]) == 4 and len(one["ships"]) == 3
    assert c.get("/api/v1/live/services/S00000000").status_code == 404 and c.get("/api/v1/live/services/x").status_code == 400
    s3 = c.get("/api/v1/live/ships/services/3").json()
    assert s3["service"]["id"] == sid and s3["missed"]
    assert c.get("/api/v1/live/ships/services/42").json()["service"] is None
