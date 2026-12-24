"""Which of IODA's internet outages count as a country going offline (worldmodel_contract.outages)."""

from worldmodel_contract import outages as O

T = 1_736_900_400  # 15 January 2025 00:20 UTC, on a ten-minute step


def dip(code, start, hours, lost, name=None):
    return {"location": f"country/{code}", "location_name": name or code, "start": start, "duration": int(hours * 3600),
            "score": lost * hours * 60}


def test_a_long_deep_dip_is_an_outage():
    got = O.real([dip("IR", T, 10, 87, "Iran")])
    assert [(o.code, o.name, round(o.hours, 1), round(o.lost)) for o in got] == [("IR", "Iran", 10.0, 87)]


def test_the_same_minute_in_many_countries_is_a_sensor_fault():
    many = [dip(c, T, 45, 25) for c in ("NZ", "AU", "US", "FR", "DE")]
    assert O.real(many) == []
    assert len(O.real(many[:4])) == 4  # a cable cut can take a few neighbours at once


def test_short_and_small_dips_are_left_out():
    assert O.real([dip("TO", T, 0.5, 90), dip("BR", T, 300, 1.1)]) == []


def test_background_traffic_alone_is_the_nightly_lull_but_backs_up_another_signal():
    night = 1_737_419_400  # on the half hour, in whole half hours
    assert O.real([dip("GB", night, 6, 36), dip("GB", night + 86_400, 6, 36)]) == []
    both = O.real([dip("GA", night, 85.5, 46), dip("GA", night - 600, 92 + 1 / 6, 1.9)])
    assert [(o.start, round(o.lost)) for o in both] == [(night, 46)]


def test_overlapping_dips_are_one_outage():
    got = O.real([dip("SY", T, 4, 44), dip("SY", T + 600, 5 + 1 / 6, 98), dip("SY", T + 86_400, 2, 30)])
    assert [(o.start, round(o.hours, 1), round(o.lost)) for o in got] == [(T, 5.3, 98), (T + 86_400, 2.0, 30)]


def test_the_same_dip_read_twice_counts_once_and_odd_rows_are_skipped():
    a = dip("CL", T, 9 + 1 / 6, 48)
    assert len(O.real([a, dict(a), {"location": "asn/123", "start": T, "duration": 7200, "score": 5000}, {"start": None}])) == 1


def test_length_in_words():
    assert [O.length(h) for h in (1.2, 9.3, 47, 116)] == ["1 hour", "9 hours", "47 hours", "5 days"]
