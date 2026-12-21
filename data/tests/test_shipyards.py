"""Shipyards: the typed list, the ships built tables (UNCTAD), the monthly yard output series (FRED,
Eurostat, China's statistics bureau) and OpenStreetMap shipyard outlines."""

from __future__ import annotations

import json

import duckdb
import httpx
from worldmodel_contract import local
from worldmodel_contract import shipyards as spec
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.connectors import shipyards as cs


def test_contract_is_valid():
    assert spec.validate() == []
    yards = spec.typed()
    assert len(yards) >= 40
    assert {"NZL", "AUS", "CHN", "KOR", "JPN", "USA"} <= {y["c"] for y in yards}
    assert spec.china_miit()[-1]["year"] >= 2025 and spec.china_miit()[-1]["completed"] > 50
    w, s, e, n = spec.square(174.8, -36.8, 4)
    assert w < 174.8 < e and s < -36.8 < n
    assert 3.9 < spec.km_between(174.8, -36.8, 174.8, -36.836) < 4.1
    assert spec.colour("CHN") != spec.colour("XYZ")


def test_settings():
    for k in ("shipyards_fetch", "shipyards_osm_fetch", "shipyards_osm_min_ha", "shipyards_watch", "shipyards_every",
              "shipyards_new_ships"):
        assert k in local.SETTINGS, k
    assert local.CHOICES["shipyards_every"] == ("monthly", "fortnightly")


def test_sources_are_registered():
    for sid in ("unctad_ships", "fred_shipbuilding", "eurostat_shipbuilding", "nbs_transport_equipment", "osm_shipyards"):
        assert sid in CONNECTORS, sid


def _fact(code, label, year, gt, share, ship="0"):
    return {"Economy": {"Code": code, "Label": label}, "Year": str(year), "ShipType": {"Code": ship, "Label": "Total"},
            "M7000": {"Value": gt}, "M5063": {"Value": share}}


FACTS = {"value": [
    _fact("0000", "World", 2025, 77_300_000, 100.0),
    _fact("156", "China", 2025, 41_600_000, 53.8),
    _fact("410", "Korea, Republic of", 2025, 21_100_000, 27.3),
    _fact("554", "New Zealand", 2025, 1200, 0.0),
    _fact("156", "China", 2025, 9_000_000, 11.0, ship="1"),          # one kind of ship only: left out
    _fact("2010", "Developing economies", 2025, 60_000_000, 78.0),   # UNCTAD group: left out
]}


def test_unctad_rows_and_stage(tmp_path):
    rows = cs.unctad_rows(FACTS)
    assert len(rows) == 5 and ("156", "China", 2025, 41_600_000, 53.8) in rows
    assert cs.unctad_entity("0000", "World") == "world"
    assert cs.unctad_entity("2010", "Developing economies") is None
    (tmp_path / "US.ShipBuilding.json").write_text(json.dumps(FACTS))
    (tmp_path / "US_ShipScrapping (1).json").write_text(json.dumps({"value": [_fact("050", "Bangladesh", 2025, 3_000_000, 40.0)]}))
    con = duckdb.connect()
    conn = CONNECTORS["unctad_ships"]()
    con.execute(f"CREATE TABLE out AS {conn.stage(con, tmp_path, 'x', 'v')}")
    got = dict(con.execute("SELECT source_code || ':' || indicator_id, value FROM out").fetchall())
    assert got["CHN:ships_built_gt"] == 41_600_000 and got["world:ships_built_share"] == 100
    assert got["BGD:ships_recycled_share"] == 40
    assert {i["id"] for i in conn.listed_indicators} == {spec.BUILT_GT, spec.BUILT_SHARE, spec.RECYCLED_GT, spec.RECYCLED_SHARE}


def test_unctad_download_falls_back_to_known_version(tmp_path):
    asked = []

    def handler(req: httpx.Request) -> httpx.Response:
        asked.append(str(req.url))
        if "reportMetadata" in str(req.url):
            return httpx.Response(404)
        return httpx.Response(200, json=FACTS)

    conn = CONNECTORS["unctad_ships"](client=httpx.Client(transport=httpx.MockTransport(handler)))
    conn.download(tmp_path, "x")
    assert any(f"/US.ShipBuilding/{cs.UNCTAD_VERSION}/Facts" in u for u in asked)
    assert (tmp_path / "US.ShipScrapping.json").exists() and not list(tmp_path.glob("*.meta.json"))


def test_fred_stage(tmp_path):
    (tmp_path / "IPG3366S.csv").write_text("observation_date,IPG3366S\n2026-09-01,118.2\n2026-10-01,.\n2026-11-01,120.5\n")
    con = duckdb.connect()
    conn = CONNECTORS["fred_shipbuilding"]()
    con.execute(f"CREATE TABLE out AS {conn.stage(con, tmp_path, 'x', 'v')}")
    assert con.execute("SELECT count(*), max(value) FROM out WHERE source_code = 'USA' AND freq = 'M'").fetchone() == (2, 120.5)


def test_eurostat_stage(tmp_path):
    body = {"id": ["freq", "geo", "time"], "size": [1, 3, 2],
            "dimension": {"freq": {"category": {"index": {"M": 0}}},
                          "geo": {"category": {"index": {"EU27_2020": 0, "EA20": 1, "DE": 2}}},
                          "time": {"category": {"index": {"2026-09": 0, "2026-10": 1}}}},
            "value": {"0": 101.0, "1": 102.5, "2": 99.0, "3": 98.0, "4": 110.0, "5": 111.5}}
    (tmp_path / "sts_inpr_m_C301.json").write_text(json.dumps(body))
    con = duckdb.connect()
    conn = CONNECTORS["eurostat_shipbuilding"]()
    con.execute(f"CREATE TABLE out AS {conn.stage(con, tmp_path, 'x', 'v')}")
    got = {(c, str(d)): v for c, d, v in con.execute("SELECT source_code, period_start, value FROM out").fetchall()}
    assert got == {("eu", "2026-09-01"): 101.0, ("eu", "2026-10-01"): 102.5,
                   ("DEU", "2026-09-01"): 110.0, ("DEU", "2026-10-01"): 111.5}


NBS_LIST_HTML = """<ul>
<li><a href="./202612/t20261215_1.html">1. Industrial Production Operation in November 2026</a></li>
<li><a href="./202612/t20261215_2.html">National Economy Kept Stable in November</a></li>
<li><a href="/english/PressRelease/202611/t20261114_3.html">Industrial Production Operation in October 2026</a></li>
</ul>"""

NBS_PAGE = """<table>
<tr><td>Item</td><td>November</td><td>January-November</td></tr>
<tr><td>Manufacture of Automobiles</td><td>9.1</td><td>8.0</td></tr>
<tr><td>Manufacture of Railway, Ship, Aerospace and Other Transport Equipment</td><td>11.7</td><td>12.3</td></tr>
</table>"""


def test_nbs_links_and_growth():
    links = cs.release_links(NBS_LIST_HTML)
    assert [str(m) for m, _ in links] == ["2026-10-01", "2026-11-01"]
    assert links[1][1] == "https://www.stats.gov.cn/english/PressRelease/202612/t20261215_1.html"
    assert cs.transport_growth(NBS_PAGE) == 11.7
    assert cs.transport_growth("<table><tr><td>x</td></tr></table>") is None


def test_nbs_download_and_stage(tmp_path, monkeypatch):
    monkeypatch.setattr(cs, "NBS_GAP", 0)

    def handler(req: httpx.Request) -> httpx.Response:
        u = str(req.url)
        if u == cs.NBS_LIST:
            return httpx.Response(200, text=NBS_LIST_HTML)
        if "index_" in u:
            return httpx.Response(404)
        return httpx.Response(200, text=NBS_PAGE)

    conn = CONNECTORS["nbs_transport_equipment"](client=httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(conn, "last_vintage_dir", lambda raw: None)
    conn.download(tmp_path, "x")
    assert sorted(p.name for p in tmp_path.glob("nbs_*.html")) == ["nbs_2026-10.html", "nbs_2026-11.html"]
    con = duckdb.connect()
    con.execute(f"CREATE TABLE out AS {conn.stage(con, tmp_path, 'x', 'v')}")
    assert con.execute("SELECT count(*), max(value) FROM out WHERE source_code = 'CHN'").fetchone() == (2, 11.7)


def _square(lon, lat, d):
    return [{"lon": lon, "lat": lat}, {"lon": lon + d, "lat": lat}, {"lon": lon + d, "lat": lat + d},
            {"lon": lon, "lat": lat + d}, {"lon": lon, "lat": lat}]


def test_osm_shipyard_rows():
    body = {"elements": [
        {"type": "way", "id": 1, "tags": {"industrial": "shipyard", "name": "Big Yard", "operator": "Yard Co"},
         "geometry": _square(129.4, 35.5, 0.01)},     # about 100 ha
        {"type": "way", "id": 2, "tags": {"landuse": "shipyard"}, "geometry": _square(174.7, -36.8, 0.0005)},  # under 1 ha
    ]}
    rows = cs.shipyard_rows(body)
    assert len(rows) == 1
    layer, fid, name, rank, props, _, _geom = rows[0]
    assert (layer, fid, name, rank) == (spec.OSM_LAYER, "w1", "Big Yard", 1)
    assert props["operator"] == "Yard Co" and props["ha"] > 50 and props["osm"] == "way/1"
    assert 'industrial"="shipyard"' in cs.shipyard_query(170, -50, 10)
