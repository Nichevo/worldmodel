"""Power plants (WRI) and power lines (gridfinder GeoPackage) on small fixtures made in the test."""

import json
from datetime import date
import sqlite3
import struct

import duckdb
import pytest
from worldmodel_data.build import build
from worldmodel_data.config import Paths
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.connectors.power import _gpkg_wkb, _wkb_lines, grid_rows
from worldmodel_data.vintage_store import VintageStore

GPPD = """country,country_long,name,gppd_idnr,capacity_mw,latitude,longitude,primary_fuel,other_fuel1,commissioning_year,owner
NZL,New Zealand,Manapouri,NZL0001,850,-45.52,167.28,Hydro,,1971,Meridian Energy
NZL,New Zealand,Wairakei,NZL0002,161,-38.62,176.10,Geothermal,,1958,Contact Energy
NZL,New Zealand,Nowhere,NZL0003,10,,,Wind,,,
AUS,Australia,Odd plant,AUS0001,5,-30.0,150.0,Hamster wheel,,2001,
"""


def line_wkb(points, order="<"):
    b = struct.pack(order + "bII", 1 if order == "<" else 0, 2, len(points))
    for x, y in points:
        b += struct.pack(order + "dd", x, y)
    return b


def gpkg_blob(wkb: bytes) -> bytes:
    # magic, version 0, flags: little-endian with a 2D envelope (code 1: 32 bytes), srs 4326
    return b"GP" + bytes([0, 0b00000011]) + struct.pack("<i", 4326) + struct.pack("<4d", 0, 1, 0, 1) + wkb


def make_gpkg(path):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE gpkg_geometry_columns (table_name TEXT, column_name TEXT)")
    con.execute("INSERT INTO gpkg_geometry_columns VALUES ('grid', 'geom')")
    con.execute("CREATE TABLE grid (fid INTEGER PRIMARY KEY, geom BLOB, source TEXT)")
    con.execute("INSERT INTO grid (geom, source) VALUES (?, 'osm')", [gpkg_blob(line_wkb([(174.70, -36.90), (174.75, -36.85), (174.80, -36.80)]))])
    con.execute("INSERT INTO grid (geom, source) VALUES (?, 'gridfinder')", [gpkg_blob(line_wkb([(174.2, -36.5), (174.4, -36.3)], ">"))])
    con.execute("INSERT INTO grid (geom, source) VALUES (?, 'osm')", [gpkg_blob(line_wkb([(174.71, -36.91), (174.72, -36.92)]))])
    con.commit()
    con.close()


def test_geopackage_lines(tmp_path):
    assert _wkb_lines(_gpkg_wkb(gpkg_blob(line_wkb([(1, 2), (3, 4)])))) == [[[1.0, 2.0], [3.0, 4.0]]]
    path = tmp_path / "grid.gpkg"
    make_gpkg(path)
    rows = grid_rows(path)
    by = {r[1]: r for r in rows}
    assert set(by) == {"174_-37_1", "174_-37_2"}  # mapped and predicted kept apart, one row a 1° square
    assert by["174_-37_1"][3] == 1 and by["174_-37_1"][6]["type"] == "MultiLineString"


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("power")
    (tmp / "wri").mkdir()
    (tmp / "wri" / "global_power_plant_database.csv").write_text(GPPD, encoding="utf-8")
    (tmp / "grid").mkdir()
    make_gpkg(tmp / "grid" / "grid.gpkg")
    home = Paths(tmp / "var")
    store = VintageStore(home)
    CONNECTORS["wri_gppd"]().ingest(store, tmp / "wri")
    CONNECTORS["gridfinder"]().ingest(store, tmp / "grid")
    result = build(home)
    return duckdb.connect(str(result.path), read_only=True)


def test_power_layers_built(built):
    fc = json.loads(built.execute("SELECT geojson FROM layers WHERE layer_id = 'power_plants'").fetchone()[0])
    props = [f["properties"] for f in fc["features"]]
    assert [p["name"] for p in props] == ["Manapouri", "Wairakei", "Odd plant"]  # biggest first; no place, no dot
    assert props[0] == {"name": "Manapouri", "fuel": "Hydro", "mw": 850.0, "year": 1971, "owner": "Meridian Energy", "country": "NZL"}
    assert props[2]["fuel"] == "Other"
    n = built.execute("SELECT count(*) FROM geo_features WHERE layer_id = 'power_lines'").fetchone()[0]
    assert n == 2


# ----------------------------------------------------------------------------- plant grounds (OpenStreetMap)
def _sq(lon, lat, d):
    return [{"lon": lon, "lat": lat}, {"lon": lon + d, "lat": lat}, {"lon": lon + d, "lat": lat + d}, {"lon": lon, "lat": lat + d},
            {"lon": lon, "lat": lat}]


OVERPASS = {"elements": [
    # Huntly-like coal and gas station: about 600 m square
    {"type": "way", "id": 11, "tags": {"power": "plant", "name": "Big Station", "plant:source": "coal;gas",
                                       "plant:output:electricity": "1,000 MW", "operator": "Genesis"},
     "geometry": _sq(175.15, -37.55, 0.006)},
    # a solar farm drawn as a relation of two open ways, with a hole
    {"type": "relation", "id": 22, "tags": {"power": "plant", "type": "multipolygon", "plant:source": "solar", "plant:output:electricity": "52 MWp"},
     "members": [
         {"type": "way", "role": "outer", "geometry": [{"lon": 172.0, "lat": -43.0}, {"lon": 172.01, "lat": -43.0}, {"lon": 172.01, "lat": -42.99}]},
         {"type": "way", "role": "outer", "geometry": [{"lon": 172.0, "lat": -43.0}, {"lon": 172.0, "lat": -42.99}, {"lon": 172.01, "lat": -42.99}]},
         {"type": "way", "role": "inner", "geometry": _sq(172.004, -42.996, 0.001)}]},
    # a plant that is one small building: left out
    {"type": "way", "id": 33, "tags": {"power": "plant", "plant:source": "hydro"}, "geometry": _sq(170.0, -45.0, 0.0002)},
    {"type": "node", "id": 44, "tags": {"power": "plant"}},
    # a wind farm as a site of turbines only (as Te Uku is mapped): the ground they stand on
    {"type": "relation", "id": 66, "tags": {"power": "plant", "type": "site", "name": "Te Uku Wind Farm", "plant:source": "wind",
                                            "plant:output:electricity": "64.4 MW"},
     "members": [{"type": "node", "role": "", "lat": la, "lon": lo} for la, lo in
                 [(-37.8638, 174.9496), (-37.8725, 174.9622), (-37.9058, 174.9649), (-37.8919, 174.9788), (-37.88, 174.96)]]},
    # a hydro scheme as a site relation: the powerhouse area counts, the penstock line does not
    {"type": "relation", "id": 55, "tags": {"power": "plant", "type": "site", "name": "Lake Station", "plant:source": "hydro"},
     "members": [{"type": "way", "role": "", "geometry": _sq(175.6, -38.0, 0.002)},
                 {"type": "way", "role": "", "geometry": [{"lon": 175.6, "lat": -38.0}, {"lon": 175.61, "lat": -38.01}]},
                 {"type": "node", "role": "", "lat": -38.0, "lon": 175.6}]},
]}


def test_site_rows():
    from worldmodel_data.connectors.power import osm_mw, site_boxes, site_rows

    assert osm_mw({"plant:output:electricity": "1.2 GW"}) == 1200 and osm_mw({"plant:output:electricity": "500 kW"}) == 0.5
    assert osm_mw({"plant:output:electricity": "yes"}) is None
    assert site_boxes()[:4] == [(160, -50), (160, -40), (170, -50), (170, -40)] and len(set(site_boxes())) == 504  # NZ first, each once
    rows = {r[1]: r for r in site_rows(OVERPASS)}
    assert set(rows) == {"w11", "r22", "r55", "r66"}
    assert rows["r66"][4]["fuel"] == "Wind" and rows["r66"][3] == 1 and len(rows["r66"][6]["coordinates"][0]) == 5  # 4 corners
    assert rows["r55"][4]["fuel"] == "Hydro" and rows["r55"][6]["type"] == "Polygon" and 3 < rows["r55"][4]["ha"] < 5
    big = rows["w11"]
    assert big[2] == "Big Station" and big[4]["fuel"] == "Coal" and big[4]["mw"] == 1000 and big[4]["operator"] == "Genesis"
    assert big[3] == 2 and 30 < big[4]["ha"] < 40 and big[6]["type"] == "Polygon"
    solar = rows["r22"]
    assert solar[2] == "Solar power plant" and solar[4]["fuel"] == "Solar" and solar[4]["mw"] == 52
    assert len(solar[6]["coordinates"]) == 2  # the outer ring joined from two ways, and the hole
    assert solar[3] == 1 or solar[4]["ha"] > 70


def test_sites_built(tmp_path):
    tmp = tmp_path
    (tmp / "osm").mkdir()
    (tmp / "osm" / "osm_power_160_-60_20.json").write_text(json.dumps(OVERPASS), encoding="utf-8")
    home = Paths(tmp / "var")
    CONNECTORS["osm_power_sites"]().ingest(VintageStore(home), tmp / "osm")
    con = duckdb.connect(str(build(home).path), read_only=True)
    got = con.execute("SELECT feature_id, rank FROM geo_features WHERE layer_id = 'power_sites' ORDER BY 1").fetchall()
    assert [g[0] for g in got] == ["r22", "r55", "r66", "w11"]


def test_sites_download(tmp_path, monkeypatch):
    """Squares read in turn, one too big read as four; a square with no usable answer is skipped,
    and three in a row stop the run."""
    from worldmodel_data.connectors import power

    monkeypatch.setattr(power, "BUSY_WAITS", (0, 0))

    class R:
        def __init__(self, code, body=b'{"elements": []}'):
            self.status_code, self.content = code, body

    asked = []
    late = b'{"elements": [], "remark": "runtime error: Query timed out in \\"query\\" at line 1 after 600 seconds."}'

    def post(url, data, timeout):
        asked.append(data["data"])
        n = len(asked)
        return R(200, late) if n == 2 else R(400, b"<html>no</html>") if n >= 8 else R(200)

    c = CONNECTORS["osm_power_sites"]()
    c.gap = 0
    c._client = type("C", (), {"post": staticmethod(post)})()
    c.download(tmp_path, "2026-11-28")
    files = sorted(p.name for p in tmp_path.glob("osm_power_*.json"))
    assert len(asked) == 10 and len(files) == 6  # 1 whole square, 4 quarters, 1 more square, then 3 refused (bad request)
    assert "osm_power_160_-50_10.json" in files and any(f.endswith("_5.json") for f in files)
    done = json.loads((tmp_path / "fetched.json").read_text())
    assert len(done) == 3
    progress = json.loads((tmp_path / "progress.json").read_text())
    assert progress["read"] == 3 and progress["squares"] == 504 and progress["stopped"].startswith("refused")
    assert progress["areas"]["New Zealand"] == {"read": 3, "of": 4} and progress["last_read"] == date.today().isoformat()
    assert c.more_due(tmp_path)  # squares still to read: the next refresh runs it again
    skipped = json.loads((tmp_path / "skipped.json").read_text())
    assert len(skipped) == 3 and progress["skipped"] == 3 and "no" in progress["last_remark"]

    # the next refresh starts with squares that did not fail; the skipped ones wait at the back
    nxt = tmp_path.parent / "next"
    nxt.mkdir()
    monkeypatch.setattr(c, "last_vintage_dir", lambda raw_dir: tmp_path)
    monkeypatch.setattr(power, "BOXES_A_RUN", 1)
    asked.clear()
    c._client = type("C", (), {"post": staticmethod(lambda url, data, timeout: asked.append(data["data"]) or R(200))})()
    c.download(nxt, "2026-11-29")
    first = next(iter(json.loads((nxt / "fetched.json").read_text()).keys() - done.keys()))
    assert first not in skipped


def test_sites_busy_server(tmp_path, monkeypatch):
    """The main Overpass server at capacity: asked again after a wait, then the next server answers
    and is asked first from then on; all of them busy stops the run with a clear failure."""
    from worldmodel_data.connectors import power

    monkeypatch.setattr(power, "BUSY_WAITS", (0, 0))
    monkeypatch.setattr(power, "BOXES_A_RUN", 2)
    busy = b"# 502 Gateway Timeout\n\nThis Overpass API server is currently at capacity."
    hosts = []

    def post(url, data, timeout):
        hosts.append(url.split("/")[2])
        ok = "private.coffee" in url
        return type("R", (), {"status_code": 200 if ok else 502, "content": b'{"elements": []}' if ok else busy})()

    c = CONNECTORS["osm_power_sites"]()
    c.gap = 0
    c._client = type("C", (), {"post": staticmethod(post)})()
    c.download(tmp_path, "2026-11-28")
    assert hosts == ["overpass-api.de"] * 3 + ["maps.mail.ru"] * 3 + ["overpass.private.coffee"] * 2  # three tries, then the next; it stays first
    assert len(list(tmp_path.glob("osm_power_*.json"))) == 2

    # out of time: stops before asking, keeps what it read, and the next refresh resumes there
    monkeypatch.setattr(power, "RUN_MINUTES", 0)
    c3 = CONNECTORS["osm_power_sites"]()
    c3._client = c._client
    hosts.clear()
    (tmp_path / "y").mkdir()
    with pytest.raises(power.ConnectorError, match="ran out of time"):
        c3.download(tmp_path / "y", "2026-11-28")
    assert hosts == []
    monkeypatch.setattr(power, "RUN_MINUTES", 20)

    c2 = CONNECTORS["osm_power_sites"]()
    c2._client = type("C", (), {"post": staticmethod(lambda url, data, timeout: type("R", (), {"status_code": 429, "content": busy})())})()
    with pytest.raises(power.ConnectorError, match="busy"):
        c2.download(tmp_path / "x", "2026-11-28") if (tmp_path / "x").mkdir() is None else None


def test_sites_rate_limited_is_busy_not_too_big(tmp_path, monkeypatch):
    """A 200 answer whose remark says the address used its quota is a busy server (wait, then the
    next one), not a square too big (which would ask four times as often)."""
    from worldmodel_data.connectors import power

    monkeypatch.setattr(power, "BUSY_WAITS", (0,))
    monkeypatch.setattr(power, "BOXES_A_RUN", 1)
    limited = (b'{"elements": [], "remark": "runtime error: open64: 0 Success /osm3s_osm_base '
               b'Dispatcher_Client::request_read_and_idx::rate_limited. Please check /api/status for the quota of your IP address."}')
    hosts = []

    def post(url, data, timeout):
        hosts.append(url.split("/")[2])
        ok = "private.coffee" in url
        return type("R", (), {"status_code": 200, "content": b'{"elements": []}' if ok else limited})()

    c = CONNECTORS["osm_power_sites"]()
    c.gap = 0
    c._client = type("C", (), {"post": staticmethod(post)})()
    c.download(tmp_path, "2026-11-28")
    assert hosts == ["overpass-api.de"] * 2 + ["maps.mail.ru"] * 2 + ["overpass.private.coffee"]
    assert [p.name for p in tmp_path.glob("osm_power_*.json")] == ["osm_power_160_-50_10.json"]


def test_sites_run_again_until_whole(tmp_path, monkeypatch):
    """A refresh skips a monthly source fetched last week, but not one read only in part."""
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from worldmodel_data import cli

    raw = tmp_path / "raw" / "osm_power_sites" / "r" / "f"
    raw.mkdir(parents=True)
    monkeypatch.setattr(cli, "paths", lambda: SimpleNamespace(home=tmp_path))
    last = SimpleNamespace(fetch_version=CONNECTORS["osm_power_sites"].fetch_version, raw_dir="raw/osm_power_sites/r/f",
                           retrieved_at=datetime.now(timezone.utc).isoformat())
    cls = CONNECTORS["osm_power_sites"]
    (raw / "progress.json").write_text(json.dumps({"square_deg": 10, "read": 40, "squares": 504}))
    assert cli._not_due(cls, last) is None
    (raw / "progress.json").write_text(json.dumps({"square_deg": 10, "read": 504, "squares": 504}))
    assert "fetched every 30 days" in cli._not_due(cls, last)


PAGE = (b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Strict//EN" '
        b'"http://www.w3.org/TR/xhtml1/DTD/xhtml1-strict.dtd">\n<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="en">\n'
        b'<head>\n<meta http-equiv="content-type" content="text/html; charset=utf-8" lang="en"/>\n'
        b'<title>OSM3S Response</title>\n</head>\n<body>\n\n<p>The data included in this document is from '
        b'www.openstreetmap.org. The data is made available under ODbL.</p>\n'
        b'<p><strong style="color:#FF0000">Error</strong>: runtime error: %s </p>\n\n</body>\n</html>\n')


def test_overpass_error_pages_read():
    from worldmodel_data.connectors import power

    late = PAGE % b"Query timed out in &quot;query&quot; at line 3 after 181 seconds."
    assert power.overpass_remark(late) == b'runtime error: Query timed out in "query" at line 3 after 181 seconds.'
    assert power.overpass_remark(b'{"elements": []}') is None
    assert power.overpass_remark(b'{"elements": [], "remark": "runtime error: x"}') == b"runtime error: x"


def test_sites_error_page_too_big_is_split_and_other_pages_pass_to_the_next_server(tmp_path, monkeypatch):
    """Overpass sends an XHTML error page with HTTP 200 when a query fails before any output: a
    timeout there splits the square; any other error page moves on to the next server (13 Dec 2026:
    three such pages in a row stopped the whole run with nothing read)."""
    from worldmodel_data.connectors import power

    monkeypatch.setattr(power, "BUSY_WAITS", (0,))
    monkeypatch.setattr(power, "BOXES_A_RUN", 1)
    late = PAGE % b"Query timed out in &quot;query&quot; at line 3 after 181 seconds."
    odd = PAGE % b"open64: 0 Success /osm3s_osm_base Dispatcher_Client::request_read_and_idx::unknown trouble."
    asked = []

    def post(url, data, timeout):
        asked.append(url.split("/")[2])
        if len(asked) == 1:
            return type("R", (), {"status_code": 200, "content": late})()  # the whole square: too big
        if "overpass-api.de" in url:
            return type("R", (), {"status_code": 200, "content": odd})()
        return type("R", (), {"status_code": 200, "content": b'{"elements": []}'})()

    c = CONNECTORS["osm_power_sites"]()
    c.gap = 0
    c._client = type("C", (), {"post": staticmethod(post)})()
    c.download(tmp_path, "2026-12-13")
    files = sorted(p.name for p in tmp_path.glob("osm_power_*.json"))
    assert len(files) == 4 and all(f.endswith("_5.json") for f in files)  # split into four quarters
    assert asked[1:4] == ["overpass-api.de", "overpass-api.de", "maps.mail.ru"]  # page: again, then the next


def test_sites_servers_that_refuse_or_are_broken_are_left_alone_for_the_run(tmp_path, monkeypatch):
    """15 Dec 2026: overpass-api.de turned some clients away with 406 and private.coffee answered every
    query with a page saying its database was missing. Each is asked once a run, not once a square
    (twice with a wait), and the server that works answers the rest."""
    from worldmodel_data.connectors import power

    monkeypatch.setattr(power, "BUSY_WAITS", (0,))
    monkeypatch.setattr(power, "BOXES_A_RUN", 3)
    gone = PAGE % b"open64: 2 No such file or directory /opt/osm/db//osm3s_osm_base Unix_Socket::7"
    hosts = []

    def post(url, data, timeout):
        hosts.append(url.split("/")[2])
        if "overpass-api.de" in url:
            return type("R", (), {"status_code": 406, "content": b"<html>406 Not Acceptable</html>"})()
        if "private.coffee" in url:
            return type("R", (), {"status_code": 200, "content": gone})()
        return type("R", (), {"status_code": 200, "content": b'{"elements": []}'})()

    monkeypatch.setattr(power, "OVERPASS_URLS", [power.OVERPASS_URLS[0], power.OVERPASS_URLS[2], power.OVERPASS_URLS[1]])
    c = CONNECTORS["osm_power_sites"]()
    c.gap = 0
    c._client = type("C", (), {"post": staticmethod(post)})()
    c.download(tmp_path, "2026-12-15")
    assert hosts == ["overpass-api.de", "overpass.private.coffee", "maps.mail.ru", "maps.mail.ru", "maps.mail.ru"]
    servers = json.loads((tmp_path / "progress.json").read_text())["servers"]
    assert servers["overpass-api.de"]["state"] == "refused" and servers["overpass.private.coffee"]["state"] == "down"
    assert servers["maps.mail.ru"]["state"] == "ok"

    # every server turned away or broken: a failure that says so, never "waiting"
    c2 = CONNECTORS["osm_power_sites"]()
    c2._client = type("C", (), {"post": staticmethod(lambda url, data, timeout: type("R", (), {"status_code": 406, "content": b""})())})()
    monkeypatch.setattr(c2, "last_vintage_dir", lambda raw_dir: tmp_path)
    (tmp_path / "x").mkdir()
    with pytest.raises(power.ConnectorError, match="no Overpass server would take queries") as err:
        c2.download(tmp_path / "x", "2026-12-15")
    assert not isinstance(err.value, power.ConnectorWaiting) and "turned us away (HTTP 406)" in str(err.value)


def test_sites_busy_with_recent_progress_is_waiting(tmp_path, monkeypatch):
    """All servers busy: noted as waiting while a square was read in the last week, a failure after."""
    from datetime import timedelta

    from worldmodel_data.connectors import power

    monkeypatch.setattr(power, "BUSY_WAITS", (0,))
    busy = type("R", (), {"status_code": 429, "content": b"rate limited"})()
    prev = tmp_path / "prev"
    prev.mkdir()
    for days, waiting in ((2, True), (power.WAIT_DAYS + 3, False)):
        on = (date.today() - timedelta(days=days)).isoformat()
        (prev / "fetched.json").write_text(json.dumps({"10:160_-50": on}))
        c = CONNECTORS["osm_power_sites"]()
        c._client = type("C", (), {"post": staticmethod(lambda url, data, timeout: busy)})()
        monkeypatch.setattr(c, "last_vintage_dir", lambda raw_dir: prev)
        here = tmp_path / str(days)
        here.mkdir()
        with pytest.raises(power.ConnectorError) as err:
            c.download(here, "2026-12-15")
        assert isinstance(err.value, power.ConnectorWaiting) is waiting
        assert (f"the last read on {on}" if waiting else f"no square read since {on}") in str(err.value)
        assert "overpass-api.de busy (HTTP 429" in str(err.value)
