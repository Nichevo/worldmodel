"""Satellite part 3: crop health by province (NOAA VHI) and night lights (NASA Black Marble)."""

from __future__ import annotations

import json
from datetime import date

import numpy as np
import pytest

from worldmodel_api import crophealth, nightlights, sathome, worthwatch


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    worthwatch.forget()
    return tmp_path


# ----------------------------------------------------------------------------- crop health
TEXAS = """Mean data for USA Province= 44: Texas, from 2025 to 2026, weekly; version='GC_current'
for area with 'WHEA'
year,week, SMN,SMT,VCI,TCI, VHI

2025, 47, 0.223,294.16, 45.69, 22.79, 34.25,
2025, 48, 0.216,293.14, 45.81, 20.02, 32.92,
2026, 47, 0.209,292.47, 45.75, 16.86, 31.31,
2026, 48, 0.202,291.83, 47.08, 14.22, 30.65,
"""
EMPTY = """Mean data for NZL Province= , from 2026 to 2026, weekly; version='GC_current'
for cropland area only
year,week, SMN,SMT,VCI,TCI, VHI

2026, 1, 0.137,272.50, 66.26, 28.64, 47.45,
"""


def test_parse_noaa_text():
    name, rows = crophealth.parse(TEXAS)
    assert name == "Texas"
    assert rows[-1] == {"year": 2026, "week": 48, "vci": 47.1, "tci": 14.2, "vhi": 30.6} or rows[-1]["vhi"] == 30.65
    assert len(rows) == 4
    assert crophealth.parse(EMPTY)[0] is None
    assert crophealth.parse("2026, 1, x, y, z\n")[1] == []


def _fake_noaa(values: dict[int, float]):
    calls = []

    def get(url, params):
        calls.append(params)
        pid = params["provinceID"]
        if pid not in values:
            return EMPTY
        v = values[pid]
        return (f"Mean data for USA Province= {pid}: Place {pid}, from 2025 to 2026, weekly; version='GC_current'\n"
                "year,week, SMN,SMT,VCI,TCI, VHI\n"
                f"2025, 48, 0.2,290.0, 50.0, 50.0, 55.00,\n2026, 48, 0.2,290.0, {v}, {v}, {v},\n")
    return get, calls


def test_provinces_found_once_and_read(home):
    get, calls = _fake_noaa({1: 30.0, 2: 25.0, 3: 70.0})
    pv = crophealth.provinces("USA", get, 2026, sleep=lambda s: None)
    assert pv == [[1, "Place 1"], [2, "Place 2"], [3, "Place 3"]]
    n = len(calls)
    assert crophealth.provinces("USA", get, 2026, sleep=lambda s: None) == pv and len(calls) == n
    got = crophealth.read("wheat", "USA", get, date(2026, 12, 8), sleep=lambda s: None)
    assert len(got["rows"]) == 3 and calls[-1]["TagCropland"] == "WHEA" and calls[-1]["year1"] == 2025
    c = crophealth.country("wheat", "USA")
    assert c["vhi"] == 30.0 and c["provinces"] == 3 and c["stressed_share"] == 67 and c["year_before"] == 55.0
    assert [x["name"] for x in c["stressed"]] == ["Place 2", "Place 1"]
    fs = crophealth.finds()
    assert len(fs) == 1 and fs[0]["watch"] == "crop" and fs[0]["sector"] == "wheat" and fs[0]["confidence"] == "medium"
    assert "under stress" in fs[0]["title"] and fs[0]["when"] == "2026-11-25"
    assert ("wheat", "USA") not in crophealth.due(date(2026, 12, 9))
    assert ("wheat", "USA") in crophealth.due(date(2026, 12, 20))


def test_crop_so_what_and_tags():
    f = {"id": "crop:wheat:USA:stress:2026-48", "watch": "crop", "sector": "wheat", "country": "USA", "lon": None, "lat": None,
         "open": "/spotting?tab=home&door=commodity&pick=commodity:wheat"}
    sw = sathome.so_what(f, [])
    assert sw["sectors"] == ["wheat"] and "harvests" in sw["text"]
    t = sathome.tags({**f, "so_what": sw}, {})
    assert t["doors"] == ["commodity"] and "commodity:wheat" in t["picks"]
    assert sathome.age({"when_kind": "week", "when": "2026-12-02"}, sathome.datetime(2026, 12, 8, tzinfo=sathome.UTC)) == "Weekly reading 6 days old"
    assert sathome.age({"when_kind": "month", "when": "2026-10-15"}, sathome.datetime(2026, 12, 8, tzinfo=sathome.UTC)) == "Monthly picture, October 2026"


# ----------------------------------------------------------------------------- night lights
def test_tiles_and_windows():
    assert nightlights.tiles_for([174.6, -37.05, 175.0, -36.75]) == ["h35v12"]
    assert nightlights.tiles_for([169.0, -41.0, 171.0, -39.0]) == ["h34v12", "h34v13", "h35v12", "h35v13"]
    r0, r1, c0, c1 = nightlights.window("h35v12", [174.6, -37.05, 175.0, -36.75])
    assert (c0, c1) == (1104, 1200) and (r0, r1) == (1620, 1692)
    assert nightlights.window("h35v12", [150, -37, 151, -36]) is None


def test_sums_skip_fill_and_cloud():
    data = np.array([[100, 200], [65535, 50]], dtype="uint16")
    q = np.array([[0, 2], [0, 1]], dtype="uint8")
    s = nightlights.sums(data, q, (0, 2, 0, 2), "VNP46A2", scale=0.1)
    assert s == {"squares": 2, "light": 15.0, "lit": 1}
    assert nightlights.reading(s) is None
    assert nightlights.reading({"squares": 40, "light": 400.0, "lit": 10}) == {"mean": 10.0, "lit_share": 0.25, "squares": 40}


def _tile(path, value: int, product="VNP46A3", h=35, v=12):
    import h5py

    with h5py.File(path, "w") as f:
        f.attrs["HorizontalTileNumber"] = np.bytes_(f"{h:02d}")
        f.attrs["VerticalTileNumber"] = np.bytes_(f"{v:02d}")
        g = f.create_group(nightlights.GRID)
        ds = g.create_dataset(nightlights.VAR[product], data=np.full((nightlights.SIZE, nightlights.SIZE), value, dtype="uint16"))
        ds.attrs["scale_factor"] = 0.1
        g.create_dataset(nightlights.QUALITY[product], data=np.zeros((nightlights.SIZE, nightlights.SIZE), dtype="uint8"))


def test_months_read_and_find(home, tmp_path):
    values = {"2026-10": 130, "2025-10": 100}

    def get_json(url, params):
        start = params["temporalRanges"].split("..")[0]
        months = ["2026-10", "2026-09"] if start.startswith("2026") else [start[:7]]
        return {"n_pages": 1, "content": [{"name": f"VNP46A3.A{m.replace('-', '')}.h35v12.002.h5", "start": f"{m}-01", "downloadsLink": m}
                                          for m in months if m in values or m == "2026-09"]}

    def download(link, to):
        _tile(to, values.get(link, 90))
    got = nightlights.read_months({"sat_places": {}}, date(2026, 12, 8), get_json, download)
    assert got["latest"] == "2026-10"
    tab = {r["place"]: r for r in nightlights.place_table({"sat_places": {}})}
    assert tab["Auckland"]["mean"] == 13.0 and tab["Auckland"]["year_before"] == 10.0 and tab["Auckland"]["change"] == 0.3
    assert tab["Christchurch"]["change"] is None  # another tile, not in the fake files
    fs = nightlights.finds({"sat_places": {}})
    assert sorted(f["title"].split(":")[0] for f in fs) == ["Auckland", "Hamilton", "Tauranga"]
    assert fs[0]["title"].endswith(": 30% brighter at night than a year before")
    assert fs[0]["confidence"] == "low" and fs[0]["when_kind"] == "month"
    # read again: nothing new to read
    assert nightlights.read_months({"sat_places": {}}, date(2026, 12, 8), get_json, download)["read"] == 0


def test_event_lights_out(home):
    nights = {"2026-12-01": {"mean": 10.0}, "2026-12-02": {"mean": 12.0}, "2026-12-05": {"mean": 4.0}, "2026-12-06": {"mean": 5.0}}
    j = nightlights.judge_event(nights, "2026-12-03")
    assert j["drop"] == 0.591 and j["clear_after"] == 2
    d = nightlights.kept()
    d["events"]["TC1"] = {"id": "TC1", "name": "Cyclone Fina", "when": "2026-12-03", "lon": 146.8, "lat": -19.2, "nights": nights, **j}
    nightlights._save(d)
    fs = nightlights.finds({"sat_places": {}})
    assert fs[0]["title"] == "Cyclone Fina: lights 59% down since the event" and fs[0]["confidence"] == "medium"
    sw = sathome.so_what({**fs[0]}, [])
    assert "power cut" in sw["text"]
    assert "news" in sathome.tags({**fs[0], "so_what": sw}, {})["doors"]


def test_files_manifest():
    def get_json(url, params):
        assert params["regions"] == "[BBOX]W174.60 N-36.75 E175.00 S-37.05" and params["archiveSet"] == "5200"
        return {"n_pages": 1, "content": [{"name": "VNP46A2.A2026337.h35v12.002.2026340.h5", "downloadsLink": "/archive/x.h5"}, {"name": "readme.txt"}]}
    fl = nightlights.files("VNP46A2", date(2026, 12, 1), date(2026, 12, 8), [[174.6, -37.05, 175.0, -36.75]], get_json)
    assert fl == [{"name": "VNP46A2.A2026337.h35v12.002.2026340.h5", "tile": "h35v12", "day": "2026-12-03", "link": "/archive/x.h5"}]


def test_new_watches_listed():
    w = {r["watch"] for r in worthwatch.rules(rates=[], levels={})}
    assert {"lights", "crop"} <= w
    assert json.dumps(crophealth.WATCH)
