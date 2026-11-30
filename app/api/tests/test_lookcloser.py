"""Street photos, wildlife and radio for the map window: layouts copied from Panoramax, Mapillary,
iNaturalist and Radio Browser (November 2026), windows too big, the dateline, caching. Network replaced."""

from datetime import UTC, datetime

from worldmodel_api import lookcloser as lc

PMX = {"features": [{"id": "91ef63f5", "type": "Feature", "geometry": {"type": "Point", "coordinates": [174.764095, -36.8494751]},
                     "assets": {"thumb": {"href": "https://p/thumb.jpg"}, "sd": {"href": "https://p/sd.jpg"}},
                     "properties": {"datetimetz": "2025-02-13T18:50:33.220220+13:00", "view:azimuth": 195, "geovisio:producer": "Alixun",
                                    "license": "CC-BY-SA-4.0"}}]}
MLY = {"data": [{"id": "123", "geometry": {"type": "Point", "coordinates": [174.765, -36.85]}, "captured_at": 1700000000000,
                 "compass_angle": 90.5, "thumb_256_url": "https://m/256", "thumb_1024_url": "https://m/1024"}]}
INAT = {"results": [
    {"id": 1, "location": "-36.85,174.76", "taxon": {"iconic_taxon_name": "Aves", "preferred_common_name": "Tūī", "name": "Prosthemadera novaeseelandiae"},
     "photos": [{"url": "https://i/square.jpg", "license_code": "cc-by-nc"}], "time_observed_at": "2026-11-30T07:00:00+13:00",
     "user": {"login": "someone"}, "quality_grade": "research", "obscured": False, "uri": "https://www.inaturalist.org/observations/1"},
    {"id": 2, "location": None, "taxon": {}}]}
WHALE = {"results": [{"id": 3, "location": "-36.5,175.0", "taxon": {"iconic_taxon_name": "Mammalia", "preferred_common_name": "Bryde's Whale"},
                      "photos": [], "observed_on": "2026-11-26"}]}
RADIO = [{"stationuuid": "a", "name": "RNZ National", "url_resolved": "https://r/national", "geo_lat": -41.29, "geo_long": 174.78, "votes": 900, "lastcheckok": 1},
         {"stationuuid": "b", "name": "Broken", "url_resolved": "http://x", "geo_lat": -41.3, "geo_long": 174.7, "votes": 5, "lastcheckok": 0},
         {"stationuuid": "c", "name": "No place", "url_resolved": "http://y", "geo_lat": None, "geo_long": None},
         {"stationuuid": "d", "name": "Samoa FM", "url_resolved": "http://s", "geo_lat": -13.8, "geo_long": -171.8, "votes": 10, "lastcheckok": 1}]


def test_street_photos():
    asked = []

    def get(url, params=None, timeout=30):
        asked.append(url)
        return PMX if "panoramax" in url else MLY
    sp = lc.StreetPhotos(fetch_json=get)
    assert sp.get(170, -40, 180, -30)["note"].startswith("Zoom in")
    got = sp.get(174.75, -36.86, 174.78, -36.84, token="t")
    assert got["count"] == 2 and {f["properties"]["source"] for f in got["features"]} == {"Panoramax", "Mapillary"}
    p = got["features"][0]["properties"]
    assert p["picture"] == "https://p/sd.jpg" and p["facing"] == 195 and p["taken"] == "2025-02-13T18:50"
    n = len(asked)
    sp.get(174.75, -36.86, 174.78, -36.84, token="t")
    assert len(asked) == n  # the same window comes from the cache
    assert sp.get(0, 0, 0.1, 0.1, on=False)["error"]


def test_wildlife(monkeypatch):
    monkeypatch.setattr(lc.time, "sleep", lambda s: None)
    calls = []

    def get(url, params=None, timeout=30):
        calls.append(params)
        return WHALE if params.get("taxon_id") == lc.CETACEA else INAT
    w = lc.Wildlife(fetch_json=get)
    got = w.get(174, -37.5, 176, -36, now=datetime(2026, 11, 30, tzinfo=UTC))
    by = {f["properties"]["id"]: f["properties"] for f in got["features"]}
    assert by[1]["group"] == "birds" and by[1]["name"] == "Tūī" and by[1]["picture"] == "https://i/medium.jpg"
    assert by[3]["group"] == "whales" and 2 not in by
    assert calls[0]["d1"] == "2026-11-28" and calls[1]["d1"] == "2026-11-23" and "Aves" in calls[0]["iconic_taxa"]
    assert "plants" not in got["groups"]
    assert w.get(-180, -90, 180, 90)["note"].startswith("Zoom in")


def test_radio(tmp_path):
    r = lc.Radio(folder=tmp_path, fetch_json=lambda url, params=None, timeout=30: RADIO)
    nz = r.get(170, -48, 180, -34, wait=True)
    assert [f["properties"]["name"] for f in nz["features"]] == ["RNZ National"]
    assert r.get(180, -20, 200, -10)["features"][0]["geometry"]["coordinates"][0] == 188.2  # Samoa east of the dateline
    assert (tmp_path / "stations.json").exists()
    again = lc.Radio(folder=tmp_path, fetch_json=lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    assert again.get(170, -48, 180, -34, wait=True)["count"] == 1  # the saved list
