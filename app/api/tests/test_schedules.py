"""Cargo ships on schedule: ETA history, port lists, line schedules, lateness and learned routes."""

from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from pathlib import Path

from worldmodel_api import schedules
from worldmodel_api.schedules import Schedules

FIX = Path(__file__).parent / "fixtures" / "ports"
NOW = datetime(2026, 11, 27, 0, 0, tzinfo=timezone.utc).timestamp()


def test_eta_text_gets_the_nearest_year():
    assert schedules.eta_ts("27/11 22:00 UTC", NOW) == datetime(2026, 11, 27, 22, tzinfo=timezone.utc).timestamp()
    assert schedules.eta_ts("03/01 06:00 UTC", NOW) == datetime(2027, 1, 3, 6, tzinfo=timezone.utc).timestamp()
    assert schedules.eta_ts("00/00 24:60 UTC", NOW) is None


def test_port_lists_parse():
    akl = schedules.parse_poal((FIX / "poal_arrivals.html").read_text())
    assert [r["name"] for r in akl] == ["MACHIAVELLI", "SPINNAKER SW", "JPO AQUARIUS", "CMA CGM DUTCH HARBOR"]
    jpo = akl[2]
    assert jpo["imo"] == 9220316 and jpo["voyage"] == "644S" and jpo["prev"] == "BRISBANE" and jpo["next"] == "NELSON"
    assert jpo["arrival"] == datetime(2026, 11, 26, 20, 0, tzinfo=timezone.utc).timestamp()
    assert akl[0]["imo"] is None and akl[1]["next"] is None
    trg = schedules.parse_tauranga((FIX / "tauranga.html").read_text())
    assert [(r["name"], r["state"]) for r in trg] == [("KIRIBATI CHIEF", "in_port"), ("CAPE SERRAT", "expected"),
                                                      ("ANL TASMAN TRADER", "expected"), ("CMA CGM SEATTLE", "departed")]
    assert trg[0]["cargo"] == "General Cargo" and trg[1]["cargo"] is None
    assert trg[2]["arrival"] == datetime(2026, 11, 27, 2, 30, tzinfo=timezone.utc).timestamp()  # 15:30 NZDT


def test_eta_history_voyages_and_slipping(tmp_path):
    s = Schedules(tmp_path)
    t = NOW - 5 * 86400
    s.note_eta(1, "SHANGHAI", "12/12 14:00 UTC", now=t)
    s.note_eta(1, "SHANGHAI", "12/12 14:00 UTC", now=t + 600)  # no change: not kept again
    s.note_eta(1, "SHANGHAI", "13/12 20:00 UTC", now=t + 3 * 86400)
    v = s.voyages(1)
    assert len(v) == 1 and len(v[0]["history"]) == 2 and v[0]["moved_h"] == 30
    st = s.status(1, {"imo": 9950143, "name": "CAPE SERRAT"}, {"lat": -30, "lon": 170, "speed_kn": 14}, None, now=NOW)
    assert st["measured_by"] == "ship" and st["late_h"] == 30 and st["state"] == "late"
    s.note_eta(1, "BUSAN", "20/12 00:00 UTC", now=NOW)
    assert len(s.voyages(1)) == 2


def test_port_booking_moves_and_actual_arrival(tmp_path):
    s = Schedules(tmp_path)
    arr = NOW + 3600
    row = {"name": "SPINNAKER SW", "imo": 9580003, "arrival": arr, "departs": arr + 86400, "state": "expected", "prev": "TOWNSVILLE"}
    s.record_bookings("auckland", [row], now=NOW - 86400)
    s.record_bookings("auckland", [{**row, "arrival": arr + 10 * 3600}], now=NOW - 3600)
    b = s.booking_for(9580003, "SPINNAKER SW", NOW)
    assert b and len(b["versions"]) == 2 and b["arrival"] == int(arr + 10 * 3600)
    st = s.status(7, {"imo": 9580003, "name": "SPINNAKER SW"}, {}, None, now=NOW)
    assert st["measured_by"] == "port" and st["late_h"] == 10 and st["state"] == "on_time"
    # it arrives 30 h after its first booking: seen stopping in Auckland
    s.note_stop(7, {"name": "Auckland", "country": "New Zealand", "locode": "NZAKL"}, now=arr + 30 * 3600)
    st = s.status(7, {"imo": 9580003, "name": "SPINNAKER SW"}, {}, None, now=arr + 31 * 3600)
    assert st["late_h"] == 30 and st["state"] == "late" and st["arrived_at"] == int(arr + 30 * 3600)
    s.save(now=NOW)
    again = Schedules(tmp_path)
    assert again.booking_for(9580003, None, NOW)["arrival"] == int(arr + 10 * 3600)


def test_line_schedule_wins(tmp_path):
    s = Schedules(tmp_path)
    body = [{"carrierServiceName": "Southern Star", "vesselSchedules": [{"vesselIMONumber": "9251638", "transportCalls": [
        {"location": {"UNLocationCode": "NZLYT", "locationName": "Lyttelton"}, "carrierExportVoyageNumber": "647S",
         "timestamps": [{"eventTypeCode": "ARRI", "eventClassifierCode": "PLN", "eventDateTime": "2026-11-27T22:00:00Z"},
                        {"eventTypeCode": "ARRI", "eventClassifierCode": "EST", "eventDateTime": "2026-11-29T00:00:00Z"}]}]}]}]
    got = schedules.parse_dcsa(body)
    assert got["service"] == "Southern Star" and got["calls"][0]["locode"] == "NZLYT"
    s.carrier["9251638"] = {**got, "at": NOW, "carrier": "maersk"}
    st = s.status(3, {"imo": 9251638, "name": "OLIVIA MAERSK"}, {}, None, now=NOW)
    assert st["measured_by"] == "line" and st["late_h"] == 26 and st["state"] == "late"
    assert schedules.line_of("OLIVIA MAERSK") is None and schedules.line_of("MAERSK OLIVIA")[1] == "maersk"
    assert schedules.line_of("ANL TASMAN TRADER") == ("CMA CGM (ANL)", "cmacgm")


def test_route_learned_after_two_loops(tmp_path):
    s = Schedules(tmp_path)
    t = NOW - 80 * 86400
    loop = ["Tauranga", "Auckland", "Brisbane", "Sydney", "Melbourne"]
    for i, p in enumerate(loop + loop + loop[:1]):
        s.note_stop(9, {"name": p, "locode": p[:5].upper()}, now=t + i * 7 * 86400)
        s.note_move(9, now=t + i * 7 * 86400 + 86400)
    r = s.route(9)
    assert r["loop"] == loop + ["Tauranga"] and r["times"] == 2 and r["round_days"] == 35
    s2 = Schedules(tmp_path / "b")
    for i, p in enumerate(["Napier", "Tauranga", "Shanghai"]):
        s2.note_stop(5, {"name": p}, now=t + i * 86400 * 4)
        s2.note_move(5, now=t + i * 86400 * 4 + 3600)
    assert s2.route(5)["loop"] is None and s2.route(5)["ports"] == ["Napier", "Tauranga", "Shanghai"]


def test_stop_and_move_make_one_call(tmp_path):
    s = Schedules(tmp_path)
    port = {"name": "Tauranga", "locode": "NZTRG"}
    s.note_stop(4, port, now=NOW)
    s.note_stop(4, port, now=NOW + 3600)
    s.note_move(4, now=NOW + 7200)
    s.note_stop(4, port, now=NOW + 3 * 3600)  # shifting berth: the same call
    assert len(s.calls[4]) == 1 and s.calls[4][0]["left"] is None
    s.note_move(4, now=NOW + 5 * 3600)
    s.note_stop(4, port, now=NOW + 20 * 86400)  # back a few weeks later: a new call
    assert len(s.calls[4]) == 2


def test_ships_table_gets_on_time(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from worldmodel_api import live, main
    from worldmodel_api.shipstore import ShipStore

    ships = live.Ships(store=ShipStore(tmp_path / "ships"), settings=lambda: {"ship_schedules": True})
    ships.store.note(111, name="CAPE SERRAT", imo=9950143, kind=70, destination="SHANGHAI", now=time.time())
    ships.store.note(222, name="KORIMAKO", kind=52, now=time.time())
    ships.schedules.note_eta(111, "SHANGHAI", "12/12 14:00 UTC", now=time.time() - 86400)
    ships.schedules.note_eta(111, "SHANGHAI", "14/12 14:00 UTC", now=time.time())
    monkeypatch.setattr(live, "SHIPS", ships)
    c = TestClient(main.app)
    got = c.get("/api/v1/live/ships/table").json()["rows"]
    by = {r["id"]: r for r in got}
    assert by[111]["on_time"] == "late" and by[111]["late_h"] == 48 and "on_time" not in by[222]
    assert [r["id"] for r in c.get("/api/v1/live/ships/table?ontime=late").json()["rows"]] == [111]
    sch = c.get("/api/v1/live/ships/schedule/111").json()
    assert sch["voyages"][-1]["moved_h"] == 48 and sch["route"]["loop"] is None
    assert c.get("/api/v1/live/ships/schedule/222").status_code == 404
    ships.schedules.record_bookings("tauranga", [{"name": "CAPE SERRAT", "imo": 9950143, "arrival": time.time() + 3600,
                                                  "departs": None, "state": "expected"}])
    board = c.get("/api/v1/live/schedules").json()
    assert board["rows"][0]["name"] == "CAPE SERRAT" and board["rows"][0]["id"] == 111 and board["rows"][0]["port"] == "Tauranga"
    assert c.get("/api/v1/live/schedules/reliability").json()["lines"] == []
    assert [p["id"] for p in c.get("/api/v1/live/ports").json()["ports"]] == ["NZTRG"]
    port = c.get("/api/v1/live/ports/NZTRG").json()
    assert port["port"]["name"] == "Tauranga" and port["coming"][0]["ship"] == "CAPE SERRAT" and port["summary"]["calls"] == 0
    assert c.get("/api/v1/live/ports/NZXXX").status_code == 404 and c.get("/api/v1/live/ports/a%20b").status_code == 400


def test_australian_port_lists_parse():
    syd = schedules.parse_nsw((FIX / "nsw_botany.html").read_text(), NOW)
    assert [r["name"] for r in syd] == ["Morning Ibis", "OOCL Chicago"]  # in port with no arrival row, and shifts: left out
    chi = syd[1]
    assert chi["arrival"] == datetime(2026, 11, 27, 13, 1, tzinfo=timezone.utc).timestamp()  # 00:01 AEDT on the 28th
    assert chi["prev"] == "Fremantle" and chi["next"] == "Auckland" and chi["state"] == "expected" and chi["imo"] is None
    vic = {r["name"]: r for r in schedules.parse_vic((FIX / "vic.html").read_text())}
    assert set(vic) == {"MSC New Haven VIII", "Maea", "Adria Ace", "Green Wave", "Star Japan"}  # pilot codes dropped
    assert vic["Green Wave"]["state"] == "in_port" and vic["Green Wave"]["next"] == "Auckland"
    assert vic["Adria Ace"]["state"] == "departed" and vic["MSC New Haven VIII"]["prev"] == "Sydney"
    assert vic["Star Japan"]["departs"] == datetime(2026, 12, 4, 8, 0, tzinfo=timezone.utc).timestamp()
    assert set(schedules.PARSERS) == {k for k, p in schedules.PORT_LISTS.items() if p["url"]}


def test_otago_csv_and_hong_kong_xml():
    page = (FIX / "otago_page.html").read_text()
    assert schedules.otago_csv_link(page).endswith("WebsiteShipping-VesselSchedule-1795806909.csv")
    ot = {r["name"]: r for r in schedules.parse_otago((FIX / "otago_all.csv").read_text())}
    assert set(ot) == {"Maersk Innoshima", "African Isabelle", "Tsukuyomi Eternity"}  # fishing, cruise and departure-only left out
    inn = ot["Maersk Innoshima"]
    assert inn["imo"] == 9348170 and inn["voyage"] == "INN646N" and inn["prev"] == "Timaru" and inn["next"] == "Tauranga"
    assert inn["arrival"] == datetime(2026, 11, 28, 8, 0, tzinfo=timezone.utc).timestamp()  # 21:00 NZDT
    assert inn["departs"] > inn["arrival"] and inn["cargo"] == "Containers"
    assert ot["African Isabelle"]["cargo"] == "Logs" and ot["Tsukuyomi Eternity"]["next"] is None  # 'Sea'
    due = schedules.parse_hk((FIX / "hk_due.xml").read_text(), "expected")
    assert [r["name"] for r in due] == ["ANL OTAGO"]  # the tug is left out
    assert due[0]["arrival"] == datetime(2026, 11, 28, 7, 0, tzinfo=timezone.utc).timestamp() and due[0]["prev"] == "TAURANGA"
    both = schedules.merge_hk([due, schedules.parse_hk((FIX / "hk_arrived.xml").read_text(), "in_port"),
                               schedules.parse_hk((FIX / "hk_departed.xml").read_text(), "departed")])
    abie = next(r for r in both if r["name"] == "ABIE")
    assert abie["state"] == "departed" and abie["departs"] == datetime(2026, 11, 27, 11, 12, tzinfo=timezone.utc).timestamp()
    assert "callsign" not in abie and abie["cargo"].startswith("Tanker")


def test_singapore_api_rows_merge():
    due = {"data": [{"vesselParticulars": {"vesselName": "MAERSK KOWLOON", "imoNumber": "9784270", "callSign": "9V1", "flag": "SG"},
                     "duetoArriveTime": "2026-11-27 14:30:00", "locationFrom": "PORT KLANG", "locationTo": "PASIR PANJANG"},
                    {"vesselParticulars": [{"vesselName": "EVER GIVEN", "imoNumber": "9811000"}],
                     "dueToArriveTime": "2026-11-28T06:00:00+08:00", "locationFrom": "COLOMBO"}]}
    arrived = [{"vesselParticulars": {"vesselName": "MAERSK KOWLOON", "imoNumber": "9784270"}, "arrivedTime": "2026-11-27 15:10:00",
                "locationFrom": "PORT KLANG", "locationTo": "PEBGA"}]
    leaving = [{"vesselParticulars": {"vesselName": "MAERSK KOWLOON", "imoNumber": "9784270"}, "duetoDepartTime": "2026-11-28 09:00:00",
                "nextPort": "JAKARTA"},
               {"vesselParticulars": {"vesselName": "NO ARRIVAL KNOWN", "imoNumber": "9000001"}, "duetoDepartTime": "2026-11-28 09:00:00"}]
    rows = schedules.merge_sg([schedules.parse_sg(due, "expected"), schedules.parse_sg(arrived, "in_port"),
                               schedules.parse_sg(leaving, "leaving")])
    by = {r["name"]: r for r in rows}
    assert set(by) == {"MAERSK KOWLOON", "EVER GIVEN", "NO ARRIVAL KNOWN"}
    assert by["NO ARRIVAL KNOWN"]["arrival"] is None  # kept for the call it arrived for on an earlier day
    k = by["MAERSK KOWLOON"]
    assert k["imo"] == 9784270 and k["state"] == "in_port" and k["prev"] == "PORT KLANG" and k["next"] == "JAKARTA"
    assert k["arrival"] == datetime(2026, 11, 27, 7, 10, tzinfo=timezone.utc).timestamp()  # 15:10 Singapore time
    assert k["departs"] == datetime(2026, 11, 28, 1, 0, tzinfo=timezone.utc).timestamp()
    assert by["EVER GIVEN"]["arrival"] == datetime(2026, 11, 27, 22, 0, tzinfo=timezone.utc).timestamp()


def test_singapore_needs_its_key(tmp_path, monkeypatch):
    monkeypatch.delenv("SG_OCEANSX_API_KEY", raising=False)
    monkeypatch.setattr(schedules, "PORT_LISTS", {"singapore": schedules.PORT_LISTS["singapore"]})
    s = Schedules(tmp_path)
    s.fetch_ports(None)  # no key: nothing asked
    assert "needs a free key" in s.notes["singapore"]


def test_liner_listed_for_several_calls_is_not_copied_each_hour(tmp_path):
    s = Schedules(tmp_path)
    day = 86400
    rows = [{"name": "JPO AQUARIUS", "imo": 9220316, "arrival": NOW + d * day, "departs": None, "state": "expected"} for d in (1, 22, 43)]
    for h in range(4):
        s.record_bookings("auckland", rows, now=NOW + h * 3600)
    assert [c["first"][1] for c in s.bookings["NZAKL|9220316"]] == [NOW + day, NOW + 22 * day, NOW + 43 * day]
    # copies saved by the old code are joined when the file is read
    s.bookings["NZAKL|9220316"].append(dict(s.bookings["NZAKL|9220316"][0], versions=[]))
    s.dirty = True
    s.save(now=NOW)
    assert len(Schedules(tmp_path).bookings["NZAKL|9220316"]) == 3


def test_ship_that_comes_often_is_not_counted_late(tmp_path):
    """A barge in and out of Singapore every two days: each visit is its own call against its own booking, not one call
    pushed back a month."""
    s, h = Schedules(tmp_path), 3600
    row = {"name": "KOI 2", "imo": None, "departs": None}
    for i in range(6):
        due = NOW + i * 48 * h
        s.record_bookings("singapore", [{**row, "arrival": due, "state": "expected"}], now=due - 20 * h)
        s.record_bookings("singapore", [{**row, "arrival": due + h, "state": "in_port"}], now=due + 2 * h)
    calls = s.bookings["SGSIN|KOI2"]
    assert len(calls) == 6 and [c["arrived_at"] - c["first"][1] for c in calls] == [h] * 6
    assert [bool(c.get("over")) for c in calls] == [True] * 5 + [False]
    hist = s.port_history("SGSIN", 30, {}, now=NOW + 10 * 86400 + 6 * h)
    assert hist["summary"]["calls"] == 6 and hist["summary"]["arr_late"] == 0
    assert hist["summary"]["gone"] == 5 and hist["summary"]["in_port_now"] == 1


def test_ship_running_late_stays_one_call(tmp_path):
    """Two days late, and noticed only after its booked time: the list has shown it all along, so it is the same call.
    A list that never says who has come in (Auckland's) has it down as another call by then."""
    h = 3600
    row = {"name": "SLOW ONE", "imo": 9000001, "departs": None, "state": "expected"}
    for where, key, calls in (("singapore", "SGSIN|9000001", 1), ("auckland", "NZAKL|9000001", 2)):
        s = Schedules(tmp_path / where)
        for t in range(0, 40, 4):
            s.record_bookings(where, [{**row, "arrival": NOW + (10 if t < 24 else 58) * h}], now=NOW + t * h)
        assert len(s.bookings[key]) == calls
    # moved while its time was still ahead: one call everywhere
    s = Schedules(tmp_path / "ahead")
    s.record_bookings("auckland", [{**row, "arrival": NOW + 48 * h}], now=NOW)
    s.record_bookings("auckland", [{**row, "arrival": NOW + 120 * h}], now=NOW + h)
    assert len(s.bookings["NZAKL|9000001"]) == 1 and len(s.bookings["NZAKL|9000001"][0]["versions"]) == 2


def test_two_visits_in_one_list_keep_their_own_times(tmp_path):
    """A fuel barge listed for two visits four days apart: read every hour, neither booking moves."""
    s = Schedules(tmp_path)
    rows = [{"name": "AWANUIA", "imo": 9425136, "arrival": NOW + d * 86400, "departs": None, "state": "expected"} for d in (1, 5)]
    for t in range(6):
        s.record_bookings("auckland", rows[::-1] if t % 2 else rows, now=NOW + t * 3600)
    assert [(c["arrival"], len(c["versions"])) for c in s.bookings["NZAKL|9425136"]] == [(NOW + 86400, 1), (NOW + 5 * 86400, 1)]
    # the same page read twice in NSW: in port and leaving, then back again next week
    calls = schedules._calls_of("Buena Amistad", [{"kind": "arr", "at": NOW + 7 * 86400, "place": "Brisbane"}, {"kind": "dep", "at": NOW + 8 * 86400, "place": ""},
                                                  {"kind": "arr", "at": NOW - 86400, "place": "Yeosu"}, {"kind": "dep", "at": NOW + 3600, "place": "Brisbane", "in_port": True}])
    assert [(c["arrival"], c["departs"], c["state"], c["prev"], c["next"]) for c in calls] == [
        (NOW - 86400, NOW + 3600, "in_port", "Yeosu", "Brisbane"), (NOW + 7 * 86400, NOW + 8 * 86400, "expected", "Brisbane", None)]


def test_saved_calls_lose_other_visits_bookings(tmp_path):
    """Bookings saved by older versions, which joined a ship's visits: only the latest visit's own times are kept, and a
    true delay stays."""
    d, h = 86400, 3600
    call = lambda vers, **k: {"port": "Singapore", "locode": "SGSIN", "name": "X", "imo": 1, "first": vers[0][:2], "versions": vers, "arrival": vers[-1][1], "departs": None, **k}  # noqa: E731
    often = call([[NOW - 20 * d, NOW - 19 * d, None], [NOW - 12 * d, NOW - 11 * d, None], [NOW - d, NOW, None], [NOW - 12 * h, NOW + 6 * h, None]], arrived_at=NOW - 11 * d)
    got = schedules._own(often)
    assert got["first"] == [NOW - d, NOW] and len(got["versions"]) == 2 and "arrived_at" not in got
    beside = call([[NOW, NOW + 2 * d, None], [NOW, NOW + 6 * d, None], [NOW + h, NOW + 2 * d, None], [NOW + h, NOW + 6 * d, None]])
    assert [v[1] for v in schedules._own(beside)["versions"]] == [NOW + 6 * d] * 2
    late = call([[NOW - 9 * d, NOW, None], [NOW - 5 * d, NOW + 3 * d, None], [NOW + 2 * d, NOW + 5 * d, None]], arrived_at=NOW + 5 * d)
    assert schedules._own(late) == late


def test_board_measures_each_call_on_its_own(tmp_path, monkeypatch):
    """A ship booked into Auckland, moved 30 hours, then into Tauranga as first booked: only the Auckland row is late, and
    the ship's own ETA is beside the port it says it is going to."""
    from fastapi.testclient import TestClient

    from worldmodel_api import journeys, live, main
    from worldmodel_api.shipstore import ShipStore

    now, h = time.time(), 3600
    ships = live.Ships(store=ShipStore(tmp_path / "ships"), settings=lambda: {"ship_schedules": True})
    ships.store.note(333, name="ANL TASMAN TRADER", imo=9123456, kind=70, destination="NZAKL", now=now)
    row = {"name": "ANL TASMAN TRADER", "imo": 9123456, "departs": None, "state": "expected"}
    ships.schedules.record_bookings("auckland", [{**row, "arrival": now + 10 * h}], now=now - 30 * h)
    ships.schedules.record_bookings("auckland", [{**row, "arrival": now + 40 * h, "prev": "SHANGHAI PT", "cargo": "Container"}], now=now)
    ships.schedules.record_bookings("tauranga", [{**row, "arrival": now + 90 * h}], now=now)
    ships.schedules.note_eta(333, "NZAKL", datetime.fromtimestamp(now + 40 * h, timezone.utc).strftime("%d/%m %H:%M UTC"), now=now)
    monkeypatch.setattr(live, "SHIPS", ships)
    akl = {"name": "Auckland", "country": "New Zealand", "locode": "NZAKL", "lat": -36.843, "lon": 174.781}
    monkeypatch.setattr(journeys, "ports", lambda q: {"code": {"NZAKL": akl}, "name": {"AUCKLAND": akl}})
    got = {r["port"]: r for r in TestClient(main.app).get("/api/v1/live/schedules?days=7").json()["rows"]}
    assert got["Auckland"]["state"] == "late" and got["Auckland"]["late_h"] == 30 and got["Auckland"]["own_eta"]
    assert got["Auckland"]["prev"] == "Shanghai" and got["Auckland"]["cargo"] == "Containers"
    assert got["Tauranga"]["state"] == "not_tracked" and got["Tauranga"]["late_h"] == 0 and got["Tauranga"]["own_eta"] is None


def test_tauranga_single_quoted_table_ids():
    html = (FIX / "tauranga.html").read_text().replace('id="pot-data-table-', "id='pot-data-table-")
    html = re.sub(r"id='pot-data-table-(\d+)\"", r"id='pot-data-table-\1'", html)
    assert len(schedules.parse_tauranga(html)) == 4


def test_punctuality_late_in_and_late_out(tmp_path):
    """A ship booked into Auckland arrives 30 h late and leaves 20 h late (made up 10 h in port);
    then it is booked into Tauranga, and that booking has slipped 14 h so far."""
    s = Schedules(tmp_path)
    arr, dep = NOW - 4 * 86400, NOW - 3 * 86400
    row = {"name": "SPINNAKER SW", "imo": 9580003, "arrival": arr, "departs": dep, "state": "expected"}
    s.record_bookings("auckland", [row], now=arr - 2 * 86400)
    s.note_stop(7, {"name": "Auckland", "country": "New Zealand", "locode": "NZAKL"}, now=arr + 30 * 3600)
    s.note_move(7, now=dep + 20 * 3600)
    nxt = {"name": "SPINNAKER SW", "imo": 9580003, "arrival": NOW + 86400, "departs": NOW + 2 * 86400, "state": "expected"}
    s.record_bookings("tauranga", [nxt], now=NOW - 86400)
    s.record_bookings("tauranga", [{**nxt, "arrival": NOW + 86400 + 14 * 3600, "departs": NOW + 2 * 86400 + 14 * 3600}], now=NOW - 3600)
    # a call at a port with no list, measured on arrival against the ship's own first ETA
    s.note_eta(7, "NOUMEA", "15/11 00:00 UTC", now=NOW - 14 * 86400)
    s.note_stop(7, {"name": "Noumea", "country": "New Caledonia", "locode": "NCNOU"}, now=datetime(2026, 11, 15, 6, tzinfo=timezone.utc).timestamp())
    s.note_move(7, now=datetime(2026, 11, 16, 6, tzinfo=timezone.utc).timestamp())
    p = s.punctuality(7, 9580003, "SPINNAKER SW", now=NOW)
    noumea, akl, trg = p["calls"]
    assert noumea["by"] == "ship" and noumea["arr_late_h"] == 6 and noumea["dep_late_h"] is None and noumea["stay_h"] == 24
    assert akl["stage"] == "left" and akl["arr_late_h"] == 30 and akl["dep_late_h"] == 20 and akl["in_port_h"] == -10
    assert akl["arr_state"] == "late" and akl["dep_state"] == "on_time" and akl["seen_by"] == "ais"
    assert trg["stage"] == "coming" and trg["arr_late_h"] == 14 and trg["dep_late_h"] == 14 and trg["arr_state"] == "expected_on_time"
    assert p["now"] is trg
    sm = p["summary"]
    assert sm["arrivals"] == 2 and sm["arr_late"] == 1 and sm["departures"] == 1 and sm["late_in"] == 1 and sm["late_in_late_out"] == 0
    # the port's own departed time wins over what we saw
    s.record_bookings("auckland", [{**row, "departs": dep + 22 * 3600, "state": "departed"}], now=NOW)
    akl = s.punctuality(7, 9580003, None, now=NOW)["calls"][1]
    assert akl["dep_at"] == int(dep + 22 * 3600) and akl["dep_late_h"] == 22


def test_destination_just_left_is_set_aside(tmp_path):
    """Crews often leave the last leg typed in after leaving: 'CNSGH > AUBNE' a ship that has just
    left Brisbane is not going back there; its next booking in a port list is used instead."""
    from worldmodel_api.journeys import going_to

    bne = {"name": "Brisbane", "country": "Australia", "locode": "AUBNE", "lon": 153.17, "lat": -27.38}
    akl = {"name": "Auckland", "country": "New Zealand", "locode": "NZAKL", "lon": 174.78, "lat": -36.84}
    index = {"code": {"AUBNE": bne, "NZAKL": akl}, "name": {"BRISBANE": bne, "AUCKLAND": akl}}
    d = {"destination": "CNSGH > AUBNE", "last_port": {"name": "Brisbane", "country": "Australia", "locode": "AUBNE"},
         "last_port_at": NOW - 3 * 86400, "speed_kn": 15.6}
    g = going_to(d, index, {"port": "Auckland", "locode": "NZAKL"}, NOW)
    assert g["port"] is akl and g["by"] == "booking" and g["stale"]["locode"] == "AUBNE"
    assert going_to(d, index, None, NOW)["port"] is None
    # still alongside in Brisbane (stopped, last there just now): the typed port stands
    assert going_to({**d, "speed_kn": 0, "last_port_at": NOW - 600}, index, None, NOW)["port"] is bne
    # a different port typed: kept
    assert going_to({**d, "destination": "NZ AKL"}, index, None, NOW)["by"] == "typed"


def test_voyage_over_once_seen_arriving_and_leaving(tmp_path):
    s = Schedules(tmp_path)
    s.note_eta(5, "NZ AKL", "29/11 07:30 UTC", now=NOW + 12 * 3600)
    arr = datetime(2026, 11, 29, 10, tzinfo=timezone.utc).timestamp()
    s.note_stop(5, {"name": "Auckland", "country": "New Zealand", "locode": "NZAKL"}, now=arr)
    s.note_move(5, now=arr + 22 * 3600)
    st = s.status(5, {"imo": 9300001, "name": "X"}, {"lat": -35.5, "lon": 175.5, "speed_kn": 17.9}, None, now=arr + 32 * 3600)
    assert st["voyage_done"]["port"] == "Auckland" and st["measured_by"] is None and st["estimate"] is None
    s.note_eta(5, "NZ TRG", "01/12 07:30 UTC", now=arr + 33 * 3600)  # a new destination: a new voyage
    assert s.status(5, {"imo": 9300001, "name": "X"}, {}, None, now=arr + 34 * 3600)["voyage_done"] is None


def test_port_history_late_on_time_and_time_in_port(tmp_path):
    """Auckland: one ship booked and seen arriving 30 h late, leaving 20 h late (stayed 14 h); one
    booked and on time, stayed a day; one with no booking, seen only over AIS, came from Tauranga.
    Summary, weeks, lines and where they came from add up; the coming call is kept apart."""
    s = Schedules(tmp_path)
    akl = {"name": "Auckland", "country": "New Zealand", "locode": "NZ AKL"}
    trg = {"name": "Tauranga", "country": "New Zealand", "locode": "NZTRG"}
    a1, d1 = NOW - 10 * 86400, NOW - 9 * 86400 - 12 * 3600
    s.record_bookings("auckland", [{"name": "MAERSK ONE", "imo": 1000001, "arrival": a1, "departs": d1, "state": "expected"}], now=a1 - 3 * 86400)
    s.note_stop(1, akl, now=a1 + 30 * 3600)
    s.note_move(1, now=d1 + 20 * 3600)
    a2, d2 = NOW - 5 * 86400, NOW - 4 * 86400
    s.record_bookings("auckland", [{"name": "SWIRE TWO", "imo": 1000002, "arrival": a2, "departs": d2, "state": "expected"}], now=a2 - 3 * 86400)
    s.note_stop(2, akl, now=a2 + 3600)
    s.note_move(2, now=d2 + 3600)
    s.note_stop(3, trg, now=NOW - 4 * 86400)
    s.note_move(3, now=NOW - 3.5 * 86400)
    s.note_stop(3, akl, now=NOW - 3 * 86400)
    s.note_move(3, now=NOW - 2 * 86400)
    s.record_bookings("auckland", [{"name": "MAERSK ONE", "imo": 1000001, "arrival": NOW + 2 * 86400, "departs": NOW + 3 * 86400,
                                    "state": "expected"}], now=NOW - 3600)
    ships = {1: {"name": "MAERSK ONE", "imo": 1000001}, 2: {"name": "SWIRE TWO", "imo": 1000002}, 3: {"name": "PLAIN THREE", "imo": None}}
    h = s.port_history("NZAKL", 30, ships, now=NOW)
    assert h["port"]["id"] == "NZAKL" and h["port"]["list"]
    sm = h["summary"]
    assert sm["calls"] == 3 and sm["ships"] == 3 and sm["arrivals"] == 2 and sm["arr_late"] == 1 and sm["arr_by_port"] == 2
    assert sm["departures"] == 2 and sm["dep_late"] == 0 and sm["late_in"] == 1 and sm["late_in_late_out"] == 0
    assert sm["stays"] == 3 and sm["stay_median_h"] == 24 and sm["stay_max_h"] == 24
    assert [r["ship"] for r in h["calls"]] == ["PLAIN THREE", "SWIRE TWO", "MAERSK ONE"]
    assert h["calls"][0]["came_from"] == "Tauranga" and h["calls"][0]["arr_late_h"] is None
    assert [r["ship"] for r in h["coming"]] == ["MAERSK ONE"]
    assert sum(w["calls"] for w in h["weeks"]) == 3 and sum(w["late"] for w in h["weeks"]) == 1
    lines = {x["name"]: x for x in h["lines"]}
    assert lines["Maersk"]["late"] == 1 and lines["Swire"]["on_time"] == 1 and lines["Other or not told"]["measured"] == 0
    # a shorter window keeps only the latest calls; the port list counts its arrivals
    assert s.port_history("NZAKL", 4, ships, now=NOW)["summary"]["calls"] == 1
    seen = {p["id"]: p for p in s.ports_seen(30, now=NOW)}
    assert seen["NZAKL"]["calls"] == 3 and seen["NZAKL"]["list"] and seen["NZTRG"]["calls"] == 1
    assert s.port_history("NZXXX", 30, ships, now=NOW)["port"] is None


def test_singapore_departure_ends_a_call_from_an_earlier_day(tmp_path):
    """Departures (due and done) for a ship that arrived on an earlier day reach that call, so
    Singapore gets departures and time in port; the departures API is parsed as departed."""
    s = Schedules(tmp_path)
    h = 3600
    s.record_bookings("singapore", [{"name": "MAERSK KOWLOON", "imo": 9784270, "arrival": NOW, "departs": None, "state": "expected"}], now=NOW - 20 * h)
    s.record_bookings("singapore", [{"name": "MAERSK KOWLOON", "imo": 9784270, "arrival": NOW + 2 * h, "departs": None, "state": "in_port"}], now=NOW + 3 * h)
    # next day: only in due to depart (no arrival in that day's lists), then in departures
    due = schedules.merge_sg([schedules.parse_sg([{"vesselParticulars": {"vesselName": "MAERSK KOWLOON", "imoNumber": "9784270"},
                                                   "duetoDepartTime": "2026-11-28 08:00:00"}], "leaving")])
    assert due and due[0]["arrival"] is None and due[0]["departs"]
    s.record_bookings("singapore", due, now=NOW + 26 * h)
    done = schedules.merge_sg([schedules.parse_sg([{"vesselParticulars": {"vesselName": "MAERSK KOWLOON", "imoNumber": "9784270"},
                                                    "departedTime": "2026-11-28 11:00:00", "nextPort": "JAKARTA"}], "departed")])
    assert done[0]["state"] == "departed"
    s.record_bookings("singapore", done, now=NOW + 30 * h)
    b = s.bookings["SGSIN|9784270"][0]
    assert b["departed_at"] == datetime(2026, 11, 28, 3, 0, tzinfo=timezone.utc).timestamp() and b["next"] == "JAKARTA"
    hist = s.port_history("SGSIN", 30, {563000001: {"imo": 9784270, "name": "MAERSK KOWLOON"}}, now=NOW + 31 * h)
    r = hist["calls"][0]
    assert r["stage"] == "left" and r["stay_h"] == 25.0 and r["dep_late_h"] == 3.0  # booked 08:00, left 11:00 Singapore time
    assert hist["summary"]["departures"] == 1 and hist["summary"]["in_port_now"] == 0


def test_call_the_lists_stopped_showing_is_not_in_port_forever(tmp_path):
    s = Schedules(tmp_path)
    s.record_bookings("singapore", [{"name": "EVER GIVEN", "imo": 9811000, "arrival": NOW, "departs": None, "state": "in_port"}], now=NOW)
    ships = {563000002: {"imo": 9811000, "name": "EVER GIVEN"}}
    assert s.port_history("SGSIN", 30, ships, now=NOW + 86400)["summary"]["in_port_now"] == 1
    later = s.port_history("SGSIN", 30, ships, now=NOW + 5 * 86400)
    assert later["summary"]["in_port_now"] == 0 and later["summary"]["gone"] == 1 and later["calls"][0]["stage"] == "gone"


def test_port_history_by_day_fills_empty_days(tmp_path):
    s = Schedules(tmp_path)
    for i, d in enumerate((0, 3)):
        s.record_bookings("singapore", [{"name": f"SHIP {i}", "imo": 9000010 + i, "arrival": NOW + d * 86400, "departs": None, "state": "in_port"}], now=NOW + d * 86400)
    days = s.port_history("SGSIN", 30, {}, now=NOW + 4 * 86400)["by_day"]
    assert [x["calls"] for x in days] == [1, 0, 0, 1, 0]


def test_booking_for_uses_the_ship_index(tmp_path):
    """booking_for finds a ship's bookings through an index of the bookings by ship, rebuilt when a
    new booking key comes in (it used to go through every port's list for each ship)."""
    from worldmodel_api.schedules import Schedules

    sc = Schedules(tmp_path)
    now = time.time()
    sc.bookings["NZAKL|9300001"] = [{"port": "Auckland", "locode": "NZAKL", "name": "A", "imo": 9300001,
                                     "first": [now, now + 86400], "versions": [], "arrival": now + 86400, "departs": None}]
    assert sc.booking_for(9300001, "A", now)["locode"] == "NZAKL"
    assert sc.booking_for(9300002, "B", now) is None
    sc.bookings["NZTRG|BETA"] = [{"port": "Tauranga", "locode": "NZTRG", "name": "BETA", "imo": None,
                                  "first": [now, now + 3600], "versions": [], "arrival": now + 3600, "departs": None}]
    assert sc.booking_for(None, "Beta", now)["locode"] == "NZTRG"
