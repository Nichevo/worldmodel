"""Then and now: the newest Sentinel-2 pictures and when Esri's picture was really taken (stand-in services)."""

from __future__ import annotations

from datetime import date

from worldmodel_api import thennow, tiles


class R:
    def __init__(self, status: int, body=None) -> None:
        self.status_code, self._body = status, body

    def json(self):
        return self._body

    def raise_for_status(self):
        pass


def test_latest_s2_newest_first_one_per_day():
    seen = {}

    def post(url, body):
        seen.update(body)
        return R(200, {"features": [
            {"id": "S2C_MSIL2A_20261120T221601_R129_T60HVB_20261121T002506", "properties": {"datetime": "2026-11-20T22:16:01Z", "eo:cloud_cover": 52.7}},
            {"id": "S2C_MSIL2A_20261120T221601_R129_T60HVC_20261121T002506", "properties": {"datetime": "2026-11-20T22:16:01Z", "eo:cloud_cover": 50}},
            {"id": "S2B_MSIL2A_20261115T221559_R129_T60HVB_20261116T010510", "properties": {"datetime": "2026-11-15T22:15:59Z", "eo:cloud_cover": 5.7}},
            {"id": "not-a-scene", "properties": {"datetime": "2026-11-10T22:15:59Z", "eo:cloud_cover": 1}},
        ]})

    got = thennow.latest_s2(176.85, -39.58, days=120, post=post, today=date(2026, 12, 15))
    assert [g["day"] for g in got] == ["2026-11-20", "2026-11-15"] and got[1]["cloud"] == 5.7
    assert seen["intersects"]["coordinates"] == [176.85, -39.58] and seen["datetime"].startswith("2026-08-17")


def test_esri_taken_reads_the_versions_metadata(monkeypatch):
    urls = []

    def get(url):
        urls.append(url)
        if "waybackconfig" in url:
            return R(200, {"64776": {"itemTitle": "World Imagery (Wayback 2026-11-18)", "metadataLayerUrl": "https://m.example/World_Imagery_Metadata_2026_r11/MapServer"},
                           "1": {"itemTitle": "World Imagery (Wayback 2014-02-20)", "metadataLayerUrl": "https://m.example/old/MapServer"}})
        if "/6/query" in url:
            return R(200, {"features": []})  # nothing that sharp here
        return R(200, {"features": [{"attributes": {"SRC_DATE2": 1763510400000, "NICE_DESC": "Hawke's Bay RC", "SAMP_RES": 0.2}}]})

    t = thennow.esri_taken(176.85, -39.58, zoom=17, get=get)
    assert t == {"taken": "2025-11-19", "source": "Hawke's Bay RC", "metres": 0.2, "version": "2026-11-18"}
    assert "World_Imagery_Metadata_2026_r11/MapServer/6/query" in urls[1] and "/8/query" in urls[2]


def test_s2scene_tiles_only_for_scene_ids(monkeypatch):
    assert tiles._time("s2scene", "S2B_MSIL2A_20261115T221559_R129_T60HVB_20261116T010510")[0].startswith("S2B_")
    assert tiles._time("s2scene", "../etc")[0] == "-"
    assert tiles.fetch_upstream("s2scene", 14, 1, 1, "../etc")[0] == 404
    assert thennow.resolve("s2:S2B_MSIL2A_20261115T221559_R129_T60HVB_20261116T010510", 0, 0)[:2] == ("s2scene", "S2B_MSIL2A_20261115T221559_R129_T60HVB_20261116T010510")


def test_esri_taken_many_keeps_each_versions_date(monkeypatch, tmp_path):
    monkeypatch.setattr(thennow, "_taken", {})
    monkeypatch.setattr(thennow, "_dates_file", lambda: tmp_path / "esri_dates.json")
    monkeypatch.setattr(thennow, "esri_taken", lambda lon, lat, rel, zoom, get=None: {"taken": f"20{rel:02d}-01-01", "source": "x", "metres": 0.3, "version": None})
    got = thennow.esri_taken_many(174.7, -36.8, [15, 20])
    assert got[15]["taken"] == "2015-01-01" and got[20]["metres"] == 0.3
