"""The ship collector's saved positions, details, tables and journeys (live.py, shipstore.py, journeys.py)."""

import time

from worldmodel_api import journeys, live, live_ships
from worldmodel_api.shipflags import flag
from worldmodel_api.shipstore import ShipStore


def _ships(tmp_path, **settings):
    s = {"live_ships": True, "ships_collect": True, "ships_area": "pacific", "ships_world_every_hours": 6, **settings}
    return live.Ships(store=ShipStore(tmp_path / "ships"), settings=lambda: s)


def _pos(mmsi, lat, lon, sog=12.0, kind="PositionReport"):
    return {"MessageType": kind, "MetaData": {"MMSI": mmsi, "ShipName": "AOTEAROA", "latitude": lat, "longitude": lon},
            "Message": {kind: {"Sog": sog, "TrueHeading": 90, "NavigationalStatus": 0}}}


def test_store_thins_saves_and_reads_back(tmp_path):
    st = ShipStore(tmp_path / "ships")
    t0 = time.time() - 3 * 86400
    assert st.add(1, -36.8, 174.8, 12, 90, "A", now=t0)
    assert not st.add(1, -36.7, 174.9, 12, 90, "A", now=t0 + 60)  # within 10 minutes: not saved
    assert st.add(1, -36.6, 175.0, 12, 90, "A", now=t0 + 700, kind=70)
    assert not st.add(2, -41.3, 174.8, 0, 0, "B", now=t0 + 10) is False  # first one always saved
    assert not st.add(2, -41.3, 174.8, 0, 0, "B", now=t0 + 1000)  # still: once an hour
    got = {s["id"]: s for s in st.at(t0 + 800, [(170, -45, 180, -30)])}
    assert got[1]["lon"] == 175.0 and got[1]["kind"] == 70 and got[1]["name"] == "A" and 2 in got
    assert [p[1] for p in st.track(1, t0 - 10, t0 + 1000)] == [174.8, 175.0]
    st.tidy(30, now=t0 + 86400 * 2)  # the day is over: becomes Parquet, still readable
    assert list((tmp_path / "ships").glob("*.parquet")) and not list((tmp_path / "ships").glob("*.csv"))
    assert len(st.track(1, t0 - 10, t0 + 1000)) == 2
    st.tidy(1, now=t0 + 86400 * 5)  # past the kept days: deleted
    assert not list((tmp_path / "ships").glob("*.parquet"))


def test_collector_saves_details_and_tables(tmp_path, monkeypatch):
    monkeypatch.setenv("AISSTREAM_API_KEY", "k")
    ships = _ships(tmp_path)
    ships.take({"MessageType": "ShipStaticData", "MetaData": {"MMSI": 512000001, "ShipName": "AOTEAROA"},
                "Message": {"ShipStaticData": {"Name": "AOTEAROA", "ImoNumber": 9300001, "CallSign": "ZMA1", "Type": 71,
                                               "Dimension": {"A": 150, "B": 30, "C": 12, "D": 13}, "Destination": "NZ TRG",
                                               "Eta": {"Month": 11, "Day": 27, "Hour": 6, "Minute": 0}, "MaximumStaticDraught": 9.5}}})
    ships.take(_pos(512000001, -36.8, 174.8))
    ships.take(_pos(636000002, -33.9, 151.2, kind="StandardClassBPositionReport"))
    t = ships.table()
    assert t["total"] == 2 and t["groups"] == {"cargo": 1, "unknown": 1}
    row = next(r for r in t["rows"] if r["id"] == 512000001)
    assert (row["flag"], row["type"], row["length_m"], row["width_m"], row["destination"], row["status"]) == \
        ("New Zealand", "Cargo", 180, 25, "NZ TRG", "Under way (engine)")
    assert ships.table(q="zma1")["total"] == 1 and ships.table(group="cargo")["total"] == 1 and ships.table(flag_code="LR")["total"] == 1
    feats = ships.get(170, -45, 180, -30)["features"]
    assert feats[0]["properties"]["group"] == "cargo" and feats[0]["properties"]["heading"] == 90
    ships.store.save_details(30)
    again = _ships(tmp_path)  # details survive a restart
    assert again.store.details[512000001]["callsign"] == "ZMA1"
    saved = again.get(170, -45, 180, -30, at=time.time())
    assert [f["properties"]["id"] for f in saved["features"]] == [512000001]


def test_table_rows_kept_and_built_outside_the_lock(tmp_path, monkeypatch):
    """The ships table copies what is known under the lock and builds its rows after (the map's
    ships waited minutes behind it with 130,000 ships), keeps them TABLE_KEEP seconds, and gives the
    last rows while another ask builds new ones."""
    monkeypatch.setenv("AISSTREAM_API_KEY", "k")
    ships = _ships(tmp_path)
    ships.take(_pos(512000001, -36.8, 174.8))
    held = []
    real_row = ships._row

    def row(*a, **k):
        held.append(ships.lock.locked())
        return real_row(*a, **k)

    monkeypatch.setattr(ships, "_row", row)
    assert ships.table()["total"] == 1 and held == [False]
    ships.take(_pos(636000002, -33.9, 151.2))
    assert ships.table()["total"] == 1 and len(held) == 1  # kept: not built again
    ships._rows_build.acquire()  # another ask building: the last rows meanwhile, at once
    try:
        monkeypatch.setattr(live_ships, "TABLE_KEEP", 0.0)
        assert ships.table()["total"] == 1
    finally:
        ships._rows_build.release()
    assert ships.table()["total"] == 2  # built again once it is free
    page = ships.table()["rows"]
    page[0]["name"] = "CHANGED"  # the answer is a copy: the kept rows stay as they were
    assert all(r["name"] != "CHANGED" for r in ships.table()["rows"])


def test_table_schedules_only_the_rows_shown(tmp_path, monkeypatch):
    """Cargo ships' on-time states (a schedule look-up each, 60 s for 24,000 cargo ships) are worked out only for
    the page shown, unless the on-time filter needs every row's."""
    monkeypatch.setenv("AISSTREAM_API_KEY", "k")
    ships = _ships(tmp_path)
    for i in range(5):
        m = 512000010 + i
        ships.take({"MessageType": "ShipStaticData", "MetaData": {"MMSI": m, "ShipName": f"S{i}"},
                    "Message": {"ShipStaticData": {"Name": f"S{i}", "Type": 71}}})
        ships.take(_pos(m, -36.8, 174.8 + i / 10))
    asked = []

    def fn(m):
        asked.append(m)
        return {"state": "late" if m % 2 else "on_time", "late_h": 3}

    t = ships.table(limit=2, schedule_fn=fn)
    assert t["total"] == 5 and len(t["rows"]) == 2 and sorted(asked) == sorted(r["id"] for r in t["rows"])
    assert all(r["on_time"] in ("late", "on_time") for r in t["rows"])
    late = ships.table(limit=10, schedule_fn=fn, ontime="late")
    assert len(asked) == 5 and {r["id"] for r in late["rows"]} == {512000011, 512000013}
    ships.table(limit=10, schedule_fn=fn)  # kept with the rows: not asked again
    assert len(asked) == 5


def test_not_collecting_saves_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("AISSTREAM_API_KEY", "k")
    ships = _ships(tmp_path, ships_collect=False)
    ships.take(_pos(512000001, -36.8, 174.8))
    assert not (tmp_path / "ships").exists() and ships.world_every() == 0


def test_class_b_static_and_flags():
    got = live._static("StaticDataReport", {"ReportA": {"Valid": True, "Name": "SEA BREEZE "},
                                              "ReportB": {"Valid": True, "ShipType": 37, "CallSign": "ZM1", "Dimension": {"A": 8, "B": 4, "C": 2, "D": 2}}})
    assert got == {"name": "SEA BREEZE", "callsign": "ZM1", "kind": 37, "length_m": 12, "width_m": 4}
    assert live.ship_group(37) == "leisure" and live.ship_type_name(84) == "Tanker" and live.ship_group(None) == "unknown"
    assert flag(512123456) == ("NZ", "New Zealand") and flag(970123456) is None


def test_destination_matches_a_port():
    index = {"code": {"NZTRG": {"name": "Tauranga"}, "AUSYD": {"name": "Sydney"}}, "name": {"AUCKLAND": {"name": "Auckland"}}}
    assert journeys.match_port("NZ TRG", index)["name"] == "Tauranga"
    assert journeys.match_port("NZAKL>AU SYD", index)["name"] == "Sydney"
    assert journeys.match_port("AUCKLAND NZ", index)["name"] == "Auckland"
    assert journeys.match_port("FOR ORDERS", index) is None and journeys.match_port("", index) is None


def test_saved_at_uses_long_look_back_outside_the_pacific(tmp_path):
    st = ShipStore(tmp_path / "ships")
    t = time.time() - 4 * 3600
    st.add(1, -36.8, 174.8, 12, 90, "PACIFIC", now=t)  # in the collected area: too old after 4 hours
    st.add(2, 51.0, 1.5, 12, 90, "CHANNEL", now=t)       # from a world snapshot: still shown
    area = live.SHIP_AREAS["pacific"][1]
    got = {s["name"] for s in st.at(time.time(), [(-180, -90, 180, 90)], area, 6 * 3600 + 600)}
    assert got == {"CHANNEL"}


def test_world_snapshot_uses_the_one_connection(tmp_path, monkeypatch):
    monkeypatch.setenv("AISSTREAM_API_KEY", "k")
    ships = _ships(tmp_path)
    assert ships.wanted_boxes() == live.SHIP_AREAS["pacific"][1]
    ships.world_until = time.time() + 600  # a snapshot is on: the same connection widens to the world
    assert ships.wanted_boxes() == live.SHIP_AREAS["world"][1]
    ships.world_until = time.time() - 1
    assert ships.wanted_boxes() == live.SHIP_AREAS["pacific"][1]
    assert not hasattr(ships, "_listen_world")


def test_positions_wait_in_memory_and_are_read_with_the_rest(tmp_path, monkeypatch):
    """Positions go to disk in batches (opening the file for each one slowed the aisstream loop);
    reads, status and tidy write what is waiting first."""
    import time as _time

    from worldmodel_api import shipstore

    st = shipstore.ShipStore(tmp_path / "ships")
    st.flushed_at = _time.time()  # just flushed: the next adds wait
    now = _time.time()
    assert st.add(7, -36.8, 174.8, 12, 90, "WAITING", now=now)
    assert st.pending and not list((tmp_path / "ships").glob("*.csv"))
    got = st.at(now + 1, [(170, -40, 180, -30)])
    assert [s["name"] for s in got] == ["WAITING"] and not st.pending
    assert st.status()["ships"] == 1


def test_reading_is_apart_from_taking_in(tmp_path, monkeypatch):
    """Reports read off the connection are handed in at once even while taking them in is slow,
    so aisstream's pongs never wait behind unread reports (the 1011 keepalive drops)."""
    import json
    import threading

    ships = _ships(tmp_path)
    gate = threading.Event()
    real = ships.take

    def slow(msg, count=True):
        gate.wait(5)
        real(msg, count)

    monkeypatch.setattr(ships, "take", slow)
    started = time.time()
    for i in range(500):
        ships.hand_in(json.dumps(_pos(512000000 + i, -36.8, 174.8)))
    assert time.time() - started < 1  # not held up by the slow taking in
    gate.set()
    for _ in range(100):
        if len(ships.ships) == 500:
            break
        time.sleep(0.05)
    assert len(ships.ships) == 500 and ships.status()["let_go"] == 0
    ships.hand_in(json.dumps({"error": "Api Key Is Not Valid"}))  # a refusal is said at once, not queued
    assert ships.error.startswith("aisstream.io refused")


def test_empty_or_cut_off_day_file_still_read(tmp_path):
    import time as _t

    from worldmodel_api.shipstore import ShipStore, _day

    now = _t.time()
    store = ShipStore(tmp_path)
    tmp_path.mkdir(exist_ok=True)
    day = tmp_path / f"{_day(now)}.csv"
    day.write_text("")  # made as the app closed: guessing its layout used to fail and stop every read
    assert store.recent(3600, now) == []
    day.write_text(f'{int(now) - 60},5,-36.8,174.8,12,90,"A, B",70\n{int(now)}', newline="")  # cut off mid-row (the app writes plain \n line ends, as here)
    store.add(6, -36.9, 174.9, 0.0, None, now=now, name="NEXT")
    store.flush()
    assert day.read_text().splitlines()[-2] == str(int(now))  # the next row starts on its own line
    got = {s["id"]: s for s in store.recent(3600, now + 1)}
    assert set(got) == {5, 6} and got[5]["name"] == "A, B"
