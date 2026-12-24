"""Satellite: gas flares (burning now, by country) and mine activity (bare ground year by year)."""

from __future__ import annotations

import json
from datetime import date, timedelta

import numpy as np
import pytest

from worldmodel_api import flaring, landwatch, minewatch, plantheat, sathome, worthwatch
from worldmodel_api.routes import watches
from worldmodel_contract.spotting import KINDS


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    worthwatch.forget()
    return tmp_path


FLARES = [
    {"layer_id": "gas_flares", "item_id": "flare-1", "name": "Gas flare, Iraq", "category": "Upstream", "size": 0.7, "entity_id": "IRQ",
     "lat": 30.5, "lon": 47.6, "props": json.dumps({"bcm_before": 0.5, "year": 2025, "first_year": 2012})},
    {"layer_id": "gas_flares", "item_id": "flare-2", "name": "Gas flare, Qatar", "category": "LNG", "size": 0.05, "entity_id": "QAT",
     "lat": 25.9, "lon": 51.5, "props": json.dumps({"year": 2025})},
    {"layer_id": "gas_flares", "item_id": "flare-3", "name": "Gas flare, Iraq", "category": "Upstream", "size": 0.001, "entity_id": "IRQ",
     "lat": 30.9, "lon": 47.1, "props": "{}"},
]


def flare_q(sql, params=None):
    if "information_schema" in sql:
        return [{"x": 1}]
    if "FROM series" in sql:
        assert "e.type = 'country'" in sql  # World and the blocs would double the world figure
        return [{"entity_id": "IRQ", "name": "Iraq", "year": 2024, "indicator_id": "flare_bcm", "value": 17.9},
                {"entity_id": "IRQ", "name": "Iraq", "year": 2025, "indicator_id": "flare_bcm", "value": 18.2},
                {"entity_id": "IRQ", "name": "Iraq", "year": 2025, "indicator_id": "flare_intensity", "value": 9.0},
                {"entity_id": "NZL", "name": "New Zealand", "year": 2025, "indicator_id": "flare_bcm", "value": 0.01}]
    if "layer_id = 'gas_flares'" in sql and "size >=" not in sql:
        return [{**r, "bcm": r["size"], "kind": r["category"]} for r in FLARES if params[0] is None or r["entity_id"] == params[0]]
    return [dict(r) for r in FLARES if r["size"] >= params[-1]]  # plantheat.sites: flares big enough


def test_flares_watched_by_plant_heat(home):
    ss = plantheat.sites(flare_q)
    assert [s["id"] for s in ss] == ["gas_flares:flare-1", "gas_flares:flare-2"]  # the tiny one is not watched
    assert ss[0]["kind"] == "gas flare" and ss[0]["sector"] == "oil" and ss[1]["sector"] == "gas"


def test_flare_board(home):
    today = date(2026, 12, 9)
    for i in range(40, 0, -1):  # flare 1 burnt every day until 12 days ago
        plantheat.record((today - timedelta(days=i)).isoformat(), {"gas_flares:flare-1": [3, 40.0]} if i > 12 else {}, now=today)
    cs = flaring.countries(flare_q)
    assert cs["year"] == 2025 and cs["rows"][0]["entity_id"] == "IRQ" and cs["rows"][0]["change"] == round(18.2 / 17.9 - 1, 3)
    assert cs["rows"][0]["intensity"] == 9.0 and cs["rows"][0]["line"] == [[2024, 17.9], [2025, 18.2]]
    assert cs["world"] == round(18.2 + 0.01, 2)
    fl = flaring.flares(flare_q, None, today=today)
    one = next(f for f in fl if f["id"] == "flare-1")
    assert one["now"] == "quiet" and one["change"] == 0.4 and one["year"] == 2025
    assert next(f for f in fl if f["id"] == "flare-3")["now"] == "not watched"
    fs = plantheat.finds(flare_q, today)
    assert fs[0]["title"].startswith("Gas flare, Iraq: no heat seen") and fs[0]["sector"] == "oil"


# ----------------------------------------------------------------------------- mines
MINES = [
    {"item_id": "mine-a", "name": "Mine, Australia", "entity_id": "AUS", "km2": 40.0, "lat": -23.35, "lon": 118.05,
     "props": json.dumps({"box": [118.0, -23.4, 118.1, -23.3]})},
    {"item_id": "mine-n", "name": "Mine, New Zealand", "entity_id": "NZL", "km2": 1.2, "lat": -37.39, "lon": 175.845,
     "props": json.dumps({"box": [175.83, -37.4, 175.86, -37.38]})},
]


def mine_q(sql, params=None):
    if "information_schema" in sql:
        return [{"x": 1}]
    if "entity_id = 'NZL'" in sql:
        return [dict(r) for r in MINES if r["entity_id"] == "NZL"]
    if "lon BETWEEN" in sql:
        w, e, s, n, _ = params
        return [dict(r) for r in MINES if w <= r["lon"] <= e and s <= r["lat"] <= n]
    return [dict(r) for r in MINES[:params[0]]]


def test_mines_picked_once_each():
    ms = minewatch.mines(mine_q, {"Waikato": [175.0, -38.5, 176.5, -37.0]})
    assert [m["id"] for m in ms] == ["mine-a", "mine-n"] and ms[1]["why"] == "one of the biggest"
    assert ms[0]["box"] == [118.0, -23.4, 118.1, -23.3]


def test_trend():
    up = minewatch.trend({"2017": 100, "2018": 104, "2019": 110, "2020": 120, "2021": 150, "2022": 160})
    assert up["state"] == "growing" and up["first"] == 102 and up["last"] == 155 and up["from"] == 2017 and up["to"] == 2022
    assert minewatch.confidence(up)[0] == "medium"
    flick = minewatch.trend({"2017": 100, "2018": 100, "2019": 100, "2020": 100, "2021": 100, "2022": 200})  # only the last year
    assert flick["state"] == "steady"
    down = minewatch.trend({"2017": 80, "2018": 80, "2019": 70, "2020": 60, "2021": 50, "2022": 52})
    assert down["state"] == "shrinking" and minewatch.confidence(down)[0] == "low"
    assert minewatch.trend({"2017": 1, "2018": 2})["state"] == "unknown"


def test_bare_by_year_counts_inside_the_box(monkeypatch):
    years = list(range(2017, 2022))
    monkeypatch.setattr(landwatch, "_years", lambda: years)
    bare = KINDS.index("bare")

    def stack(z, x, y, fetch=None):
        st = np.zeros((len(years), 256, 256), dtype=np.int16)
        for i in range(len(years)):
            st[i, :, : 20 + 20 * i] = bare  # more bare ground each year
        return st
    monkeypatch.setattr(landwatch, "year_stack", stack)
    z, sq = minewatch.squares([118.0, -23.4, 118.1, -23.3])
    assert z <= 13 and 0 < len(sq) <= minewatch.MAX_SQUARES
    got = minewatch.bare_by_year([118.0, -23.4, 118.1, -23.3])
    vals = [got["years"][str(y)] for y in years]
    assert all(b > a for a, b in zip(vals, vals[1:])) and got["squares"] >= 1
    monkeypatch.setattr(landwatch, "year_stack", lambda *a, **k: None)
    assert "error" in minewatch.bare_by_year([118.0, -23.4, 118.1, -23.3])


def test_read_some_table_and_finds(home, monkeypatch):
    lines = {"mine-a": {"2017": 300, "2018": 310, "2019": 340, "2020": 400, "2021": 460, "2022": 480},
             "mine-n": {"2017": 50, "2018": 50, "2019": 51, "2020": 50, "2021": 49, "2022": 50}}
    boxes = {tuple(json.loads(m["props"])["box"]): m["item_id"] for m in MINES}
    monkeypatch.setattr(minewatch, "bare_by_year", lambda box, fetch=None: {"years": lines[boxes[tuple(box)]], "zoom": 13, "squares": 4})
    today = date(2026, 12, 9)
    assert [m["id"] for m in minewatch.due(mine_q, {}, today)][0] == "mine-n"  # New Zealand's first
    assert minewatch.read_some(mine_q, {}, most=5, today=today) == 2
    assert minewatch.due(mine_q, {}, today) == []
    assert minewatch.due(mine_q, {}, today + timedelta(days=minewatch.AGAIN_DAYS + 1)) != []
    rows = minewatch.table(mine_q, {})
    assert rows[0]["id"] == "mine-a" and rows[0]["state"] == "growing" and rows[1]["state"] == "steady"
    fs = minewatch.finds(mine_q, {})
    assert len(fs) == 1 and fs[0]["watch"] == "mine" and "up 165 ha" in fs[0]["title"] and fs[0]["when_kind"] == "yearly map"
    assert minewatch.progress(mine_q, {}) == {"watched": 2, "read": 2, "left_days": 0.0}
    sw = sathome.so_what(fs[0], [])
    assert "bare ground" in sw["text"] and any("Flares and mines" == x["label"] for x in sw["links"])


def test_mine_watch_registered():
    assert "mine" in watches.MARK_KINDS and "mine" in worthwatch.WATCHES
