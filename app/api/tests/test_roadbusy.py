"""How much traffic each stretch of road carries, from the counters along it that count its way."""

from worldmodel_api import roadbusy

NORTH = {"id": "spd:1", "lat": -36.85, "line": [[[174.75, -36.90], [174.75, -36.80]]]}
SOUTH = {"id": "spd:2", "lat": -36.85, "line": [[[174.7502, -36.80], [174.7502, -36.90]]]}


def _counter(name, yearly, lat=-36.85, lon=174.7501):
    return {"id": f"nzta:{name}", "name": name, "lat": lat, "lon": lon, "yearly": yearly, "year": 2025}


def test_only_counters_of_the_whole_road_its_way():
    counters = [
        _counter("SH1 A Rd Interchange NB (N5)", [50_000, 52_000]), _counter("SH1 A Rd Off Ramp to B Rd On Ramp NB - Virtual", [70_000, None], -36.86),
        _counter("SH1 A Rd Interchange SB", [40_000, 41_000]), _counter("SH1 A Rd On Ramp NB", [9_000, 9_000]),
        _counter("SH1 Northern Busway", [800, 800]), _counter("SH16 Northern Link NB (Link 01N59427)", [24_000, 24_000]),
        _counter("SH1 Far Rd NB", [99_000, 99_000], lon=174.76)]
    got = roadbusy.along([NORTH, SOUTH], counters, [{"id": "cam:1", "lat": -36.85, "lon": 174.751}, {"id": "cam:2", "lat": -36.85, "lon": 174.77}])
    assert (got["spd:1"]["vehicles"], got["spd:1"]["counters"], got["spd:1"]["year"]) == (61_000, 2, 2025)  # the middle of 52,000 and last year's 70,000
    assert (got["spd:2"]["vehicles"], got["spd:2"]["counters"]) == (41_000, 1)
    assert got["spd:1"]["cams"] == got["spd:2"]["cams"] == ["cam:1"]


def test_a_counter_of_both_ways_gives_half_and_only_alone():
    both = _counter("SH16 Nth of Access Rd", [22_000, None])
    assert roadbusy.along([NORTH], [both], [])["spd:1"] == {"vehicles": 11_000, "counters": 1, "year": 2024, "cams": []}
    assert roadbusy.along([NORTH], [both, _counter("SH16 C Rd NB", [30_000])], [])["spd:1"]["vehicles"] == 30_000
    assert roadbusy.along([NORTH], [], [])["spd:1"] == {"vehicles": None, "counters": 0, "year": None, "cams": []}
