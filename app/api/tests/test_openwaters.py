"""Open Waters AIS as a second ship source: parsing, merging with aisstream, past tracks and filling in history."""

import time

from worldmodel_api import live, openwaters
from worldmodel_api.shipstore import ShipStore


def _ships(tmp_path, **settings):
    s = {"live_ships": True, "ships_collect": True, "ships_area": "pacific", "openwaters_ships": True, **settings}
    return live.Ships(store=ShipStore(tmp_path / "ships"), settings=lambda: s)


def _feature(mmsi, lon, lat, seen, **p):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"mmsi": mmsi, "kind": "vessel", "seen": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seen)),
                           "source": "aishub", **p}}


class FakeOW:
    def __init__(self, points=None):
        self.points = points or []
        self.asked = 0
        self.error = None
        self.attribution = {"aishub": "Open Waters AIS (https://openwaters.io/ais/). AISHub (https://www.aishub.net)"}

    def track(self, mmsi, start, end):
        self.asked += 1
        return [p for p in self.points if start <= p[0] <= end]

    def credit(self):
        return openwaters.OpenWaters.credit(self)

    def resting(self):
        return False


def test_pieces_fit_the_anonymous_limit():
    got = openwaters.pieces([(48.0, 23.0, 57.0, 30.5), (110.0, -50.0, 180.0, 5.0)])
    assert all((e - w) <= 10 and (n - s) <= 10 for w, s, e, n in got)
    assert got[0] == (48.0, 23.0, 57.0, 30.5) and len(got) == 1 + 7 * 6
    assert len(openwaters.pieces(list(openwaters.GAP_AREAS.values()))) <= 12


def test_vessel_and_track_parsing():
    seen = time.time() - 60
    v = openwaters.vessel(_feature(470855000, 54.98, 25.01, seen, name="MUTAWA NINE ", imo=9349277, type=71, sog=0.7,
                                   heading=511, cog=303.5, eta="09-06 13:00", destination="JEBEL ALI", to_bow=75, to_stern=65,
                                   to_port=15, to_starboard=15, nav_status=5))
    assert (v["id"], v["name"], v["imo"], v["kind"], v["heading"], v["eta"], v["length_m"], v["width_m"], v["status"]) == \
        (470855000, "MUTAWA NINE", 9349277, 71, 303.5, "06/09 13:00 UTC", 140, 30, 5)
    assert abs(v["seen"] - seen) <= 1
    assert openwaters.vessel(_feature(992351000, 1, 1, seen, kind="aton")) is None
    pts = openwaters.track_points({"geometry": {"type": "LineString", "coordinates": [[174.8, -36.8], [174.9, -36.7]]},
                                   "properties": {"times": ["2026-11-29T01:44:00Z", "2026-11-29T01:00:00Z"], "sog": [11.0, 0.1],
                                                  "heading": [None, 51], "cog": [49.0, 50.0]}})
    assert [p[3] for p in pts] == [0.1, 11.0] and pts[1][4] == 49.0  # sorted by time; heading falls back to the course


def test_merge_keeps_the_newer_report(tmp_path):
    ships = _ships(tmp_path)
    now = time.time()
    ships.take({"MessageType": "PositionReport", "MetaData": {"MMSI": 1, "ShipName": "A", "latitude": -36.8, "longitude": 174.8},
                "Message": {"PositionReport": {"Sog": 12.0, "TrueHeading": 90, "NavigationalStatus": 0}}})
    got = ships.take_ow([openwaters.vessel(_feature(1, 175.5, -36.0, now - 120, type=70, name="A")),  # older: position kept
                         openwaters.vessel(_feature(2, 54.9, 25.0, now - 30, type=80, sog=10.0, name="GULF TANKER")),
                         openwaters.vessel(_feature(3, 54.0, 25.5, now - 86400, sog=0.0))])  # a day old: not drawn
    assert got == 1
    assert ships.ships[1]["lon"] == 174.8 and ships.ships[1]["via"] == "aisstream" and ships.ships[1]["kind"] == 70
    assert ships.ships[2]["via"] == "openwaters" and 3 not in ships.ships
    out = ships.get(40, 20, 60, 30)
    assert [f["properties"]["id"] for f in out["features"]] == [2] and "Open Waters" in out["note"]
    assert "via" not in out["features"][0]["properties"]
    assert ships.detail(2)["heard_via"] == "Open Waters AIS" and ships.store.details[2]["name"] == "GULF TANKER"


def test_works_without_an_aisstream_key(tmp_path, monkeypatch):
    monkeypatch.delenv("AISSTREAM_API_KEY", raising=False)
    assert "error" not in _ships(tmp_path).get(170, -45, 180, -30)
    assert "error" in _ships(tmp_path, openwaters_ships=False).get(170, -45, 180, -30)


def test_past_track_fills_positions_and_port_calls(tmp_path):
    ships = _ships(tmp_path)
    ships.port_near = lambda lon, lat: {"name": "Tauranga", "country": "New Zealand", "locode": "NZTRG"} if lon > 176 else None
    t0 = int(time.time()) - 5 * 86400
    pts = [(t0 + i * 1800, 175.0 + i * 0.1, -37.0, 12.0, 90, 0) for i in range(12)]
    pts += [(t0 + 12 * 1800 + i * 1800, 176.5, -37.6, 0.1, 0, 5) for i in range(6)]
    pts += [(t0 + 18 * 1800 + i * 1800, 176.6 + i * 0.1, -37.5, 10.0, 90, 0) for i in range(4)]
    ships._ow = FakeOW(pts)
    ships.store.note(9, kind=71, name="KIWI TRADER")
    ships.store.add(9, -37.0, 175.2, 12.0, 90, "KIWI TRADER", now=t0 + 2 * 1800 + 60)  # one position saved here already
    tr = ships.track(9, hours=7 * 24, past=True)
    assert tr["source"] == "openwaters" and tr["points"] >= len(pts) and "AISHub" in tr["credit"]
    saved = ships.store.track(9, t0 - 10, t0 + 86400)
    assert len(saved) > 1 and sum(1 for p in saved if abs(p[0] - (t0 + 2 * 1800 + 60)) < 1800) == 1  # not saved twice
    calls = ships.schedules.calls[9]
    assert calls[0]["port"]["locode"] == "NZTRG" and calls[0]["arrived"] == t0 + 12 * 1800 and calls[0]["left"] == t0 + 18 * 1800
    assert ships.store.details[9]["last_port"]["name"] == "Tauranga"
    # the filled-in day is folded into its Parquet when tidied, and still read back
    ships.store.tidy(30, now=time.time() + 2 * 86400)
    folder = tmp_path / "ships"
    assert not list(folder.glob("*.fill.csv")) and len(ships.store.track(9, t0 - 10, t0 + 86400)) == len(saved)


def test_saved_path_first_open_waters_when_none(tmp_path):
    ships = _ships(tmp_path)
    t0 = int(time.time()) - 3600 * 5
    ships._ow = FakeOW([(t0 + i * 600, 174.0 + i * 0.01, -36.0, 10.0, 90, 0) for i in range(10)])
    assert ships.track(5, hours=24)["source"] == "openwaters"  # nothing saved here: Open Waters asked
    ships._ow.asked = 0
    assert ships.track(5, hours=24)["source"] == "saved" and ships._ow.asked == 0  # saved now, so not asked again
    off = _ships(tmp_path / "off", openwaters_ships=False)
    off._ow = FakeOW([(t0, 174.0, -36.0, 10.0, 90, 0), (t0 + 600, 174.1, -36.0, 10.0, 90, 0)])
    assert off.track(6, hours=24)["points"] == 0 and off._ow.asked == 0


def test_fill_one_picks_recent_cargo_and_tankers(tmp_path):
    ships = _ships(tmp_path, openwaters_history_per_day=2)
    t0 = int(time.time()) - 86400
    ships._ow = FakeOW([(t0 + i * 900, 150.0 + i * 0.02, -34.0, 11.0, 90, 0) for i in range(20)])
    ships.store.note(11, kind=72)
    ships.store.note(12, kind=84)
    ships.store.note(13, kind=37)  # a yacht: not filled in
    assert ships.fill_one() and ships.fill_one() and ships.fill_one() is None  # two a day at most
    assert set(ships.filled()) == {11, 12} and (tmp_path / "ships" / "filled.json").exists()
    assert ships.fill_status()["today"] == 2


def test_fill_one_puts_nz_waters_first(tmp_path):
    ships = _ships(tmp_path, openwaters_history_per_day=5)
    t0 = int(time.time()) - 86400
    ships._ow = FakeOW([(t0 + i * 900, 174.0 + i * 0.02, -41.0, 11.0, 90, 0) for i in range(20)])
    ships.store.note(21, kind=72)  # a cargo ship far away, heard last
    ships.store.note(22, kind=30)  # a fishing boat off Wellington: any kind counts in NZ waters
    ships.store.note(23, kind=37)  # a yacht off Sydney: not filled in
    ships.ships = {21: {"lon": 56.0, "lat": 26.0}, 22: {"lon": 174.8, "lat": -41.3}, 23: {"lon": 151.3, "lat": -33.9},
                   24: {"lon": -176.5, "lat": -44.0}}
    ships.store.note(24, kind=52)  # a tug at the Chathams (east of the date line)
    assert ships.fill_one() and ships.fill_one() and set(ships.filled()) == {22, 24}  # NZ waters first
    assert ships.fill_one()
    assert set(ships.filled()) == {21, 22, 24} and ships.fill_one() is None
    # NZ ships come round again after 3 days, others after a week
    for m in ships.filled():
        ships.filled()[m] -= 4 * 86400
    assert ships.fill_one() and ships.fill_one() and ships.fill_one() is None
