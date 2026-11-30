"""Live satellites: SGP4 positions from CelesTrak elements (the ISS checked against wheretheiss.at
for the same second, November 2026), the map window, passes over a place. Network replaced."""

from datetime import UTC, datetime

from worldmodel_api import satellites as sats

ISS = {"ARG_OF_PERICENTER": 78.8818, "BSTAR": 0.000089403979, "CLASSIFICATION_TYPE": "U", "ECCENTRICITY": 0.0007436,
       "ELEMENT_SET_NO": 999, "EPHEMERIS_TYPE": 0, "EPOCH": "2026-11-29T21:51:05.192928", "INCLINATION": 51.6309,
       "MEAN_ANOMALY": 281.3006, "MEAN_MOTION": 15.49655675, "MEAN_MOTION_DDOT": 0, "MEAN_MOTION_DOT": 0.0000459,
       "NORAD_CAT_ID": 25544, "OBJECT_ID": "1998-067A", "OBJECT_NAME": "ISS (ZARYA)", "RA_OF_ASC_NODE": 199.9514, "REV_AT_EPOCH": 59744}
AT = datetime.fromtimestamp(1796023125, UTC)  # wheretheiss.at: lat 30.921, lon 47.264, 415.5 km, daylight


def test_iss_position(tmp_path):
    s = sats.Satellites(folder=tmp_path, fetch_json=lambda u: [ISS])
    got = s.now(["stations"], -180, -90, 180, 90, at=AT, wait=True)
    p = got["features"][0]
    lon, lat = p["geometry"]["coordinates"]
    assert abs(lat - 30.921) < 0.3 and abs(lon - 47.264) < 0.3
    assert abs(p["properties"]["height_km"] - 415) < 5 and p["properties"]["sunlit"]
    assert 92 < p["properties"]["period_min"] < 94
    assert s.now(["stations"], 0, 0, 10, 10, at=AT)["count"] == 0
    assert s.now(["stations"], -400, 0, -300, 60, at=AT)["count"] == 1  # wrapped once to the west
    assert (tmp_path / "stations.json").exists()


def test_passes_over_auckland(tmp_path):
    s = sats.Satellites(folder=tmp_path, fetch_json=lambda u: [ISS])
    got = s.passes(174.76, -36.85, days=2, start=AT, step=30)
    assert got["passes"], "the ISS passes over Auckland most days"
    first = got["passes"][0]
    assert first["max_el"] >= 10 and 0 < first["minutes"] < 15 and first["from"] in ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def test_look_straight_up():
    el, _ = sats.look((174.76, -36.85), (174.76, -36.85, 400))
    assert el > 89.9
