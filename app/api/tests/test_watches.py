"""Satellite watches: radar ship spots and our own AIS check, ships gone silent, disasters, slicks."""

from __future__ import annotations

import time
from datetime import UTC, datetime

import pytest

from worldmodel_api import darkships, disasters
from worldmodel_api.shipstore import ShipStore


class R:
    def __init__(self, status: int, body=None, content: bytes = b"", ctype: str = "application/json") -> None:
        self.status_code, self._body, self.content, self.headers = status, body, content, {"content-type": ctype}

    def json(self):
        return self._body


def _ts(s: str) -> float:
    return datetime.fromisoformat(s).replace(tzinfo=UTC).timestamp()


SAR_BODY = {"entries": [{"public-global-sar-presence:v4.0": [
    {"detectId": "a", "detectLat": -37.20, "detectLon": 174.10, "detectTimestamp": "2026-11-20T07:42:00Z", "lengthMInferred": 84.0,
     "mmsi": "", "vesselId": "", "shipName": ""},
    {"detectId": "b", "detectLat": -37.30, "detectLon": 174.30, "detectTimestamp": "2026-11-20T07:42:00Z", "lengthMInferred": 120.0,
     "mmsi": "512000001", "vesselId": "v1", "shipName": "KNOWN"},
    {"detectId": "c", "detectLat": -37.40, "detectLon": 174.50, "detectTimestamp": "2026-11-20T07:43:00Z", "lengthMInferred": 18.0,
     "mmsi": "", "vesselId": ""},
    {"detectId": "rig", "detectLat": -37.5, "detectLon": 174.6, "detectTimestamp": "2026-11-20T07:43:00Z", "likelyInfrastructure": True},
]}]}


def test_parse_report_detections():
    spots = darkships.parse_report(SAR_BODY, darkships.SAR)
    assert [s["id"] for s in spots] == ["a", "b", "c"]  # the rig is left out
    assert spots[0]["gfw_matched"] is False and spots[1]["gfw_matched"] is True
    assert spots[0]["kind"] == "radar" and spots[0]["length_m"] == 84.0
    assert spots[0]["ts"] == _ts("2026-11-20T07:42:00")


def test_report_falls_back_to_cells():
    calls = []

    def post(url, params, body):
        calls.append(params)
        if "group-by" in params:
            return R(422, {})
        cells = [{"lat": -37.2, "lon": 174.1, "date": "2026-11-01,2026-11-20", "detections": 3}]
        return R(200, {"entries": [{"public-global-sar-presence:v4.0": cells}]})
    spots = darkships.report(darkships.SAR, 174, -38, 175, -37, "2026-11-01", "2026-11-20", post=post)
    assert len(calls) == 3 and len(spots) == 2
    assert {s["gfw_matched"] for s in spots} == {True, False} and all(s["cell"] for s in spots)
    with pytest.raises(PermissionError):
        darkships.report(darkships.SAR, 174, -38, 175, -37, "a", "b", post=lambda *a: R(401))


def test_judge_uses_our_ships():
    spots = {s["id"]: s for s in darkships.parse_report(SAR_BODY, darkships.SAR)}
    t = spots["a"]["ts"]
    # a ship we saved 2 km away 10 minutes before: probably that ship
    pos = [(t - 600, 111, 174.12, -37.20, "OUR SHIP")]
    j = darkships.judge(spots["a"], pos, True)
    assert j["matched"] and j["our_match"]["mmsi"] == 111 and j["confidence"] is None
    # four other ships heard 50 km away: AIS worked there, so a big spot with no AIS is high
    pos = [(t, m, 174.6, -37.2, "") for m in range(4)]
    j = darkships.judge(spots["a"], pos, True)
    assert not j["matched"] and j["confidence"] == "high" and j["others_near"] == 4
    # small spot, nobody heard: low, and it says why
    j = darkships.judge(spots["c"], [], True)
    assert j["confidence"] == "low" and any("small boats" in r for r in j["reasons"])
    # GFW's own match wins
    assert darkships.judge(spots["b"], [], False)["matched"]


def test_radar_spots_layer(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("GFW_API_TOKEN", "t")
    store = ShipStore(tmp_path / "ships")
    rs = darkships.RadarSpots(post=lambda u, p, b: R(200, SAR_BODY), store_fn=lambda: store)
    got = rs.get(174, -38, 175, -37, now=_ts("2026-11-25T00:00:00"))
    assert got["count"] == 3 and got["unmatched"] == 2
    p = {f["properties"]["id"]: f["properties"] for f in got["features"]}
    assert p["a"]["colour"] != "#868e96" and "no saved ships" in got["note"]
    big = rs.get(-180, -85, 180, 85)
    assert "Zoom in" in big["note"]
    monkeypatch.delenv("GFW_API_TOKEN")
    assert "GFW_API_TOKEN" in darkships.RadarSpots().get(174, -38, 175, -37)["error"]


def test_went_dark(tmp_path):
    store = ShipStore(tmp_path / "ships")
    t0 = time.time() - 3 * 86400
    # ship 1: moving, then silent 20 hours, heard again 300 km on; ships 2-5 heard nearby all along
    for k in range(6):
        store.add(1, -37.0, 175.0 + k * 0.05, 12, 90, "DARKER", now=t0 + k * 700)
    store.add(1, -37.0, 178.5, 12, 90, "DARKER", now=t0 + 5 * 700 + 20 * 3600)
    for m in (2, 3, 4, 5):
        for h in range(0, 30, 1):
            store.add(m, -37.1, 175.4, 8, 90, f"S{m}", now=t0 + h * 3600 + m)
    store.flush()
    got = darkships.went_dark(store, 170, -40, 180, -35, days=7, hours=12, port_km=20, now=time.time())
    f = [x for x in got["features"] if x["properties"]["mmsi"] == 1]
    assert len(f) == 2  # the silence it came back from, and the one since its last position
    p = next(x["properties"] for x in f if x["properties"]["heard_again"])
    assert p["silent_hours"] >= 19 and p["confidence"] == "medium" and p["others_near"] == 4 and p["jump_km"] > 250  # high needs a day or more
    # at a port: left out
    got = darkships.went_dark(store, 170, -40, 180, -35, days=7, hours=12, port_km=20, now=time.time(), port_near=lambda *a: {"name": "x"})
    assert not [x for x in got["features"] if x["properties"]["mmsi"] == 1]


def test_went_dark_strict(tmp_path):
    store = ShipStore(tmp_path / "ships")
    t0 = time.time() - 3 * 86400
    # ship 1: cargo, silent twice (20 h then 30 h), far from any port; ship 6: ferry; ship 7: sat still (heard again 1 km away)
    for k in range(6):
        store.add(1, -37.0, 175.0 + k * 0.05, 12, 90, "CARGO", now=t0 + k * 700, kind=70)
        store.add(6, -37.2, 175.0 + k * 0.05, 12, 90, "FERRY", now=t0 + k * 700, kind=60)
        store.add(7, -37.3, 175.0 + k * 0.05, 12, 90, "STILL", now=t0 + k * 700, kind=70)
    store.add(1, -37.0, 177.0, 12, 90, "CARGO", now=t0 + 5 * 700 + 20 * 3600, kind=70)
    store.add(7, -37.3, 175.26, 12, 90, "STILL", now=time.time() - 3600, kind=70)
    for m in (2, 3, 4, 5):
        for h in range(0, 73, 1):
            store.add(m, -37.1, 175.4, 8, 90, f"S{m}", now=t0 + h * 3600 + m)
    store.flush()
    loose = darkships.went_dark(store, 170, -40, 180, -35, days=7, hours=12, port_km=20, now=time.time())
    strict = darkships.went_dark(store, 170, -40, 180, -35, days=7, hours=12, port_km=20, now=time.time(), strict=True)
    assert {f["properties"]["mmsi"] for f in loose["features"]} == {1, 6, 7}
    got = [f["properties"] for f in strict["features"]]
    assert [p["mmsi"] for p in got] == [1]  # one per ship; no ferry; not the one that sat still
    assert got[0]["silent_hours"] == max(p["properties"]["silent_hours"] for p in loose["features"] if p["properties"]["mmsi"] == 1)
    near_port = darkships.went_dark(store, 170, -40, 180, -35, days=7, hours=12, port_km=20, now=time.time(), strict=True,
                                    port_near=lambda lon, lat, km: {"name": "x"} if km > 20 else None)
    assert all(f["properties"]["confidence"] != "high" for f in near_port["features"])


def test_marks(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    darkships.set_mark("radar", "a", "yes", {"confidence": "high"})
    darkships.set_mark("radar", "b", "no", {"confidence": "high"})
    darkships.set_mark("radar", "c", "yes", {"confidence": "low"})
    darkships.set_mark("radar", "c", None)
    rates = darkships.hit_rates()
    assert rates == [{"kind": "radar", "confidence": "high", "yes": 1, "no": 1, "right_pct": 50}]
    with pytest.raises(ValueError):
        darkships.set_mark("radar", "a", "maybe")


EMS_ONE = {"code": "EMSR934", "name": "Earthquake in Los Santos, Panama", "reason": "A 7.7M earthquake.", "category": "Earthquake",
           "subCategory": "Ground shaking", "eventTime": "2026-10-09T17:56:00", "activationTime": "2026-10-09T23:19:00", "closed": True,
           "gdacsId": "EQ1570339", "countries": [{"name": "Panama"}], "centroid": "POINT (-80.67 8.0)",
           "extent": "POLYGON ((-81.3 7.1, -78.4 7.1, -78.4 9.6, -81.3 9.6, -81.3 7.1))",
           "stats": {"Roads [km]": "-", "Identified buildings [No.]": 20}, "aws_bucket": "https://rapidmapping-viewer.s3.eu-west-1.amazonaws.com",
           "productsPath": "https://rapidmapping.emergency.copernicus.eu/backend/EMSR934/EMSR934_products.zip",
           "aois": [{"name": "Chitré", "number": 3, "extent": "POLYGON ((-80.5 7.9, -80.3 7.9, -80.3 8.1, -80.5 8.1, -80.5 7.9))",
                     "products": [{"type": "GRA", "monitoringNumber": 0,
                                   "images": [{"sensorType": "optical", "sensorName": "GeoEye-1", "resolutionClass": "VHR1", "acquisitionTime": "2026-10-11T15:52:00"}],
                                   "layers": [{"name": "EMSR934/AOI03/GRA_PRODUCT/EMSR934_AOI03_GRA_PRODUCT_GEOEYE1_20261011_1552_ORTHO_cog.tif", "format": "cog"},
                                              {"name": "EMSR934/AOI03/GRA_PRODUCT/EMSR934_AOI03_GRA_PRODUCT_builtUpP_v1_VT", "format": "vt"}],
                                   "stats": {"Built-up": {"Office buildings": {"unit": "", "total": 65, "affected": 1}},
                                             "Estimated population": {"None": {"unit": "", "total": 43000}}, "NA": {"None": {"total": "NA"}}},
                                   "version": {"deliveryTime": "2026-10-12T10:00:00"}, "downloadPath": "https://x/EMSR934_AOI03_GRA_PRODUCT_v1.zip"}]}]}


def test_ems_detail():
    d = disasters.parse_ems_detail(EMS_ONE)
    assert d["gdacs"] == "EQ1570339" and d["lon"] == -80.67 and d["bbox"] == [-81.3, 7.1, -78.4, 9.6]
    assert d["stats"] == {"Identified buildings [No.]": 20}
    p = d["areas"][0]["products"][0]
    assert p["label"] == "Damage grading" and p["pictures"][0]["sensor"] == "GeoEye-1"
    assert len(p["layers"]) == 1 and p["layers"][0]["what"] == "builtUpP" and p["layers"][0]["draw"] == "point"
    assert p["layers"][0]["tiles"].endswith("EMSR934_AOI03_GRA_PRODUCT_builtUpP_v1_VT/{z}/{x}/{y}.pbf")
    assert {"group": "Built-up", "thing": "Office buildings", "total": 65, "affected": 1, "unit": ""} in p["counts"]
    assert all(c["group"] != "NA" for c in p["counts"])
    with pytest.raises(ValueError):
        disasters.ems_one("../etc")


def test_ems_list_and_gdacs():
    rows = disasters.parse_ems_list({"results": [{"code": "EMSR936", "countries": [{"short_name": "Ecuador"}], "category": {"slug": "flood", "name": "Flood"},
                                                  "name": "Flood in Ecuador", "centroid": "POINT (-79.62 -2.11)", "activationTime": "2026-11-16T17:02:00"}]})
    assert rows[0]["lon"] == -79.62 and rows[0]["countries"] == ["Ecuador"] and rows[0]["page"].endswith("/EMSR936/")
    g = disasters.parse_gdacs({"features": [{"geometry": {"type": "Point", "coordinates": [10, 20]},
                                             "properties": {"eventtype": "FL", "eventid": 123, "name": "Flood in X", "alertlevel": "Orange",
                                                            "fromdate": "2026-11-01T00:00:00", "url": {"report": "https://gdacs/r"}}}]})
    assert g[0]["id"] == "FL123" and g[0]["alert"] == "orange"


def test_tile_urls_only_known_sources():
    url, mz = disasters.tile_url("s2:S2B_MSIL2A_20261102T135659_R067_T20HPB_20261102T191018", 12, 1, 2)
    assert "collection=sentinel-2-l2a" in url and "assets=visual" in url and mz == 15
    url, mz = disasters.tile_url("gibs:VIIRS_SNPP_DayNightBand_ENCC:2026-11-20", 5, 3, 4)
    assert "/2026-11-20/GoogleMapsCompatible_Level8/5/4/3.png" in url and mz == 8
    for bad in ("http://evil", "s2:../../x", "gibs:Other:2026-11-20", "gibs:VIIRS_SNPP_DayNightBand_ENCC:yesterday"):
        with pytest.raises(ValueError):
            disasters.tile_url(bad, 1, 1, 1)
    assert disasters.tile("gibs:VIIRS_SNPP_DayNightBand_ENCC:2026-11-20", 12, 1, 1, get=lambda u, p: R(200)) is None  # past its max zoom


def test_pictures(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))

    def post(url, body):
        coll = body["collections"][0]
        start = body["datetime"][:10]
        feats = [{"id": f"{coll}-{start}", "bbox": [170, -40, 175, -35],
                  "properties": {"datetime": f"{start}T10:00:00Z", "eo:cloud_cover": 5}}]
        return R(200, {"features": feats})
    got = disasters.pictures(172.5, -37.5, "2026-10-01", post=post, today=datetime(2026, 11, 30).date())
    kinds = {(p["kind"], p["side"]) for p in got["pictures"]}
    assert ("sentinel-2", "before") in kinds and ("sentinel-1", "after") in kinds and ("night", "after") in kinds
    assert all(p["ai"] for p in got["pictures"])


def test_slicks():
    rows = [{"id": 3000002, "slick_timestamp": "2020-09-12T03:25:19", "machine_confidence": 0.94, "area": 16129036.9, "length": 10461.3,
             "s1_scene_id": "S1A_IW", "slick_url": "https://cerulean.skytruth.org/slicks/3000002",
             "geometry": "SRID=4326;MULTIPOLYGON(((40.59 41.15,40.60 41.15,40.60 41.16,40.59 41.16,40.59 41.15)))"}]
    f = disasters.parse_slicks(rows)
    assert f[0]["geometry"]["type"] in ("MultiPolygon", "Polygon") and f[0]["properties"]["confidence"] == "high"
    assert f[0]["properties"]["area_km2"] == 16.13
    gj = {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]},
                                                       "properties": {"id": 1, "machine_confidence": 0.6}}]}
    assert disasters.parse_slicks(gj)[0]["properties"]["confidence"] == "low"
    assert "Zoom in" in disasters.slicks(-180, -85, 180, 85)["note"]


def test_a_source_that_failed_is_not_asked_again_at_once(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    kept, calls = disasters._Kept("test-down", 3600), []

    def down():
        calls.append(1)
        raise RuntimeError("gdacs.org answered 503")
    for _ in range(3):
        with pytest.raises(RuntimeError, match="503"):
            kept.get("k", down)
    assert len(calls) == 1  # asked once; the next map moves get the same answer without waiting
    kept.failed["k"] = (time.time() - kept.RETRY_AFTER - 1, kept.failed["k"][1])
    assert kept.get("k", lambda: {"rows": [1]}) == {"rows": [1]}  # asked again once the wait is over
    assert "k" not in kept.failed


def test_events_asks_both_sources_side_by_side(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    for k in (disasters._GDACS, disasters._EMS_LIST):  # this test's failures stay in this test
        monkeypatch.setattr(k, "failed", {})
    seen = []

    def slow(url, params):
        seen.append(url)
        time.sleep(1.0)
        return R(503)
    t0 = time.time()
    got = disasters.events(3, slow)
    # side by side about 1 s, one after the other 2 s: room for a slow test machine in between
    assert time.time() - t0 < 1.8 and len(seen) == 2
    assert len(got["notes"]) == 2 and got["rows"] == []


def test_events_layer_does_not_wait_long_on_a_slow_source(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    for k in (disasters._GDACS, disasters._EMS_LIST):
        monkeypatch.setattr(k, "failed", {})

    def slow(url, params):
        time.sleep(4.0)
        return R(503)
    t0 = time.time()
    got = disasters.events(3, slow, wait=0.3)
    assert time.time() - t0 < 2.5  # waits about 0.3 s, not the source's 4 s (slack for slow test machines)
    assert got["rows"] == [] and all("slow to answer" in n for n in got["notes"])
