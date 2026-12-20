"""A cyclone on the event screen: GDACS's geometry (format as served for YANI-26, Dec 2026) made into track, points,
cone and wind areas; a green storm found for a news item by its name; the track kept on a check."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from worldmodel_api import bigevents, disasters

BASE = {"eventtype": "TC", "eventid": 1001356, "episodeid": 11, "eventname": "YANI-26", "name": "Tropical Cyclone YANI-26",
        "alertlevel": "Green", "country": "Cook Islands", "iso3": "COK", "source": "JTWC", "fromdate": "2026-12-11T18:00:00",
        "todate": "2026-12-16T18:00:00", "url": {"report": "https://www.gdacs.org/report.aspx?eventid=1001356&episodeid=11&eventtype=TC"},
        "severitydata": {"severitytext": "Tropical Storm (maximum wind speed of 157 km/h)"}}


def _f(geom: dict, **props) -> dict:
    return {"type": "Feature", "geometry": geom, "properties": {**BASE, **props}}


def _circle(x: float, y: float, r: float = 0.03, n: int = 360) -> list:
    import math

    return [[x + r * math.cos(2 * math.pi * i / n), y + r * math.sin(2 * math.pi * i / n)] for i in range(n)] + [[x + r, y]]


GEOMETRY = {"type": "FeatureCollection", "features": [
    _f({"type": "Point", "coordinates": [-165.7, -10.5]}, polygonlabel="Centroid", Class="Point_Centroid"),
    _f({"type": "Polygon", "coordinates": [_circle(-165.5, -11.5, 1.0)]}, polygonlabel="60 km/h", Class="Poly_Green"),
    _f({"type": "Polygon", "coordinates": [_circle(-165.5, -11.5, 0.6)]}, polygonlabel="120 km/h", Class="Poly_Red"),
    _f({"type": "Polygon", "coordinates": [_circle(-165.5, -11.5, 0.8)]}, polygonlabel="90 km/h", Class="Poly_Orange"),
    _f({"type": "Polygon", "coordinates": [_circle(-165.5, -11.5, 0.5)]}, polygonlabel="16/12 18:00", featuretype="WindRadii", Class="Poly_Green"),
    _f({"type": "LineString", "coordinates": [[-171.1, -7.7], [-170.3, -7.8]]}, polygonlabel="TS", forecast=False, Class="Line_Line_0"),
    _f({"type": "LineString", "coordinates": [[-165.5, -11.8], [-165.2, -11.4]]}, polygonlabel="HU", forecast=False, Class="Line_Line_1"),
    _f({"type": "LineString", "coordinates": [[-165.7, -10.5], [-165.9, -10.3]]}, polygonlabel="TD", forecast=True, Class="Line_Line_2"),
    _f({"type": "Polygon", "coordinates": [_circle(-170.3, -7.8)]}, polygonlabel="12/12 06:00 UTC", featuretype="PointRadii", key="12120600", Class="Point_Polygon_Point_1"),
    _f({"type": "Polygon", "coordinates": [_circle(-171.1, -7.7)]}, polygonlabel="11/12 18:00 UTC", featuretype="PointRadii", key="12111800", Class="Point_Polygon_Point_0"),
    _f({"type": "Polygon", "coordinates": [[[-165.7, -10.75], [-165.0, -10.0], [-166.4, -10.0], [-165.7, -10.75]]]}, polygonlabel="Uncertainty Cones", Class="Poly_Cones"),
]}


def test_parse_storm():
    s = disasters.parse_storm(GEOMETRY)
    assert s["name"] == "Tropical Cyclone YANI-26" and s["source"] == "JTWC" and s["alert"] == "green"
    assert [f["properties"]["cat"] for f in s["track"]["features"]] == ["TS", "HU", "TD"]
    assert [f["properties"]["forecast"] for f in s["track"]["features"]] == [False, False, True]
    # points in time order, at the middle of GDACS's little circles, labelled without UTC
    pts = s["points"]["features"]
    assert [p["properties"]["label"] for p in pts] == ["11/12 18:00", "12/12 06:00"]
    assert abs(pts[0]["geometry"]["coordinates"][0] + 171.1) < 0.01
    # the three wind areas, weakest first; the radii at one time left out; thinned
    assert [f["properties"]["level"] for f in s["wind"]["features"]] == ["green", "orange", "red"]
    assert all(len(f["geometry"]["coordinates"][0][0]) <= 402 for f in s["wind"]["features"])
    assert len(s["cone"]["features"]) == 1


def test_storm_across_the_dateline_is_continuous():
    body = {"features": [_f({"type": "LineString", "coordinates": [[179.5, -15], [-179.5, -16], [-178.8, -17]]},
                           polygonlabel="TS", forecast=False, Class="Line_Line_0")]}
    xs = [c[0] for c in disasters.parse_storm(body)["track"]["features"][0]["geometry"]["coordinates"]]
    assert xs == [179.5, 180.5, 181.2]


def test_green_storm_found_for_the_news_by_its_name(monkeypatch):
    calls = []

    def recent(days=90, get=None, now=None, levels="orange;red", kinds="EQ;TC;FL;VO;WF;DR"):
        calls.append(levels)
        if levels == "orange;red":
            return {"rows": []}
        body = {"features": [
            _f({"type": "Point", "coordinates": [-160.0, -14.0]}, eventid=1001353, eventname="BERTRAND-27", name="Tropical Cyclone BERTRAND-27", iso3=""),
            _f({"type": "Point", "coordinates": [-165.7, -10.5]})]}
        return {"rows": disasters.parse_gdacs(body)}
    monkeypatch.setattr(disasters, "gdacs_recent", recent)
    c = bigevents._record_for("TC", ["COK"], "2026-12-14", None, "'Pray that everything turns out well': Tropical Cyclone Yani enters Cook Islands waters")
    assert c and c["sources"]["gdacs"] == "TC1001356" and c["lon"] == -165.7
    assert calls == ["orange;red", "green;orange;red"]
    # a storm out at sea with no country is still found by its name
    c = bigevents._record_for("TC", ["WSM"], "2026-12-10", None, "Cyclone Bertrand heads south")
    assert c and c["sources"]["gdacs"] == "TC1001353"


def test_storm_word():
    assert bigevents._storm_word("YANI-26") == "YANI"
    assert bigevents._storm_word("03-20262027-27") is None
    assert bigevents._storm_word("IN-FA-26") is None  # too short to match safely


def test_gdacs_storm_asks_geometry(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    seen = {}

    class R:
        status_code = 200

        def json(self):
            return GEOMETRY

    def get(url, params):
        seen.update(url=url, params=params)
        return R()
    got = disasters.gdacs_storm(1001356, 11, get)
    assert seen["url"] == disasters.GDACS_GEOMETRY and seen["params"]["eventid"] == "1001356" and seen["params"]["episodeid"] == "11"
    assert got["track"]["features"] and got["fetched"]
    assert datetime.now(UTC)  # kept answer is read back without asking again
    assert disasters.gdacs_storm(1001356, 11, lambda u, p: (_ for _ in ()).throw(AssertionError("asked again")))["name"]


def test_headline_places():
    assert bigevents.headline_places("Crews to monitor site of extinguished Swannanoa wildfire") == ["Swannanoa"]
    assert bigevents.headline_places("Eyrewell Forest fire now contained") == ["Eyrewell Forest"]
    assert "Cook Islands" not in bigevents.headline_places("Tropical Cyclone Yani enters Cook Islands waters")
    assert bigevents.headline_places("'Bad day': Fire crews battle large forest fire as high temperatures loom") == []


def test_news_only_fire_is_placed_from_its_headline(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setattr(disasters, "gdacs_recent", lambda *a, **k: {"rows": []})
    monkeypatch.setattr(bigevents, "country_of", lambda lon, lat: "NZL" if lon > 160 else "USA")
    monkeypatch.setattr(bigevents, "_country_names", lambda iso3s: {"NZL": "New Zealand"})
    monkeypatch.setattr(bigevents, "search_news", lambda *a, **k: [])
    monkeypatch.setattr(bigevents, "match_news", lambda ev: [])
    monkeypatch.setattr(bigevents, "_ems_near", lambda ev: [])
    asked = []

    class R:
        status_code = 200

        def __init__(self, body):
            self.body = body

        def json(self):
            return self.body

    def get(url, params=None, headers=None):
        if url == bigevents.NOMINATIM:
            asked.append(params["q"])
            # a namesake in the United States first, then the Canterbury one
            return R([{"lon": "-82.4", "lat": "35.6", "display_name": "Swannanoa, North Carolina"},
                      {"lon": "172.4", "lat": "-43.37", "display_name": "Swannanoa, Waimakariri District, Canterbury, New Zealand", "addresstype": "village"}])
        return R({"features": []})
    now = datetime(2026, 12, 15, 5, 0, tzinfo=UTC)
    item = {"headline": "Crews to monitor site of extinguished Swannanoa wildfire", "date": "2026-12-12", "entities": ["NZL"]}
    ev = bigevents.from_news("gone:fire", get=get, now=now, given=item)
    assert ev["kind"] == "WF" and ev["lon"] is None
    got = bigevents.check(ev["id"], get=get, now=now, with_pictures=False)
    assert asked == ["Swannanoa, New Zealand"]
    assert got["status"] == "open" and (got["lon"], got["lat"]) == (172.4, -43.37)
    assert got["guessed"]["name"] == "Swannanoa" and got["time"]
    assert any("as the headline names it" in n for n in got["now"]["notes"])
    # later checks still look for the official record, and do not search the place again
    got = bigevents.check(ev["id"], get=get, now=now + timedelta(hours=6), with_pictures=False)
    assert asked == ["Swannanoa, New Zealand"] and got["guessed"]
    # switched off: no search
