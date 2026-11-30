"""GPS interference: planes counted into hexagons per day, poor accuracy from NACp (NIC when no
NACp), the share and colour, saved days read back, and one hexagon's strip. Network calls replaced."""

from worldmodel_api import gpsjam as gj


def plane(icao, lon, lat, nac=9, nic=8, kind="adsb_icao"):
    return {"hex": icao, "lon": lon, "lat": lat, "nac_p": nac, "nic": nic, "type": kind}


def test_bad_accuracy():
    assert gj.bad(plane("a", 0, 0, nac=7)) is True
    assert gj.bad(plane("a", 0, 0, nac=9, nic=6)) is False  # NACp decides when sent
    assert gj.bad({"hex": "a", "nic": 3}) is True
    assert gj.bad(plane("a", 0, 0, kind="mlat")) is None
    assert gj.bad({"hex": "a"}) is None


def test_hexagons_round_trip():
    for lon, lat in [(33.5, 34.5), (-170.2, -40.1), (174.8, -37.0), (0.01, 0.01)]:
        q, r = gj.hex_of(lon, lat)
        cx, cy = gj.hex_centre(q, r)
        assert abs(cx - lon) <= gj.SIZE and abs(cy - lat) <= gj.SIZE
        assert gj.hex_of(cx, cy) == (q, r)
        assert len(gj.hex_ring(q, r)) == 7


def test_round_counts_and_view(tmp_path):
    jammed = [plane(f"j{i}", 33.5, 34.5, nac=0 if i < 4 else 9) for i in range(10)]
    calm = [plane(f"c{i}", 174.8, -37.0) for i in range(6)]
    asked = []

    def get(url):
        asked.append(url)
        if "/34.5/33.5/" in url:
            return {"ac": jammed + jammed}  # the same planes twice count once
        if "/-37.0/174.8/" in url:
            return {"ac": calm}
        return {"ac": []}

    j = gj.Jam(folder=tmp_path, fetch_json=get, gap=0)
    assert j.round() == 26 and len(asked) == len(gj.CIRCLES)
    got = j.get(30, 30, 40, 40)
    f = got["features"][0]["properties"]
    assert f["planes"] == 10 and f["poor"] == 4 and f["colour"] == "#d6332a"
    assert j.get(170, -40, 180, -35)["features"][0]["properties"]["colour"] == "#3b9b5a"
    assert j.get(-190, -40, -180, -35)["count"] == 1  # wrapped once to the west
    # a saved day is read back by a new collector
    again = gj.Jam(folder=tmp_path, fetch_json=get, gap=0)
    assert again.get(30, 30, 40, 40)["features"][0]["properties"]["poor"] == 4
    strip = again.cell(f["id"])["days"]
    assert len(strip) == 7 and strip[-1]["pct"] == 40.0
    assert again.get(30, 30, 40, 40)["features"][0]["properties"]["week"] == ",,,,,,40"
    # the map's view joins the next round
    assert j.circles()[0][0] == "the area in view"
    assert gj.Jam(folder=tmp_path).get(0, 0, 1, 1, on=False)["error"]
