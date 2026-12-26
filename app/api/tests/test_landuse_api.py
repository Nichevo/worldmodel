"""Land use in view: reading the map detail's vector pieces, adding up each kind (overlaps once and in full),
satellite counts, the NZ Land Cover Database grid over a box, OpenStreetMap drawing history and the routes."""

import json
import zlib

import duckdb
import numpy as np
import pytest
from worldmodel_contract import landuse as lu

from worldmodel_api import landuse


# ----------------------------------------------------------------------------- a tiny vector tile writer
def _var(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _field(f: int, w: int, v) -> bytes:
    key = _var((f << 3) | w)
    if w == 0:
        return key + _var(v)
    return key + _var(len(v)) + v


def _zz(v: int) -> int:
    return (v << 1) ^ (v >> 31)


def _square(x0, y0, x1, y1, hole=None) -> list[int]:
    """Geometry commands for a square (clockwise in tile coordinates = exterior), with an optional hole."""
    def ring(pts):
        cmds, cx, cy = [], 0, 0
        cmds += [(1 << 3) | 1, _zz(pts[0][0] - cx), _zz(pts[0][1] - cy)]
        cx, cy = pts[0]
        cmds.append((len(pts) - 1) << 3 | 2)
        for x, y in pts[1:]:
            cmds += [_zz(x - cx), _zz(y - cy)]
            cx, cy = x, y
        cmds.append((1 << 3) | 7)
        return cmds, (cx, cy)

    def rel(cmds, start):
        return cmds
    ext = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    out, end = ring(ext)
    if hole:
        hx0, hy0, hx1, hy1 = hole
        pts = [(hx0, hy0), (hx0, hy1), (hx1, hy1), (hx1, hy0)]  # anticlockwise: a hole
        cmds = [(1 << 3) | 1, _zz(pts[0][0] - end[0]), _zz(pts[0][1] - end[1]), (3 << 3) | 2]
        cx, cy = pts[0]
        for x, y in pts[1:]:
            cmds += [_zz(x - cx), _zz(y - cy)]
            cx, cy = x, y
        cmds.append((1 << 3) | 7)
        out += cmds
    return out


def _layer(name: str, feats: list[tuple[dict, list[int]]]) -> bytes:
    keys, vals, body = [], [], b""
    for props, geom in feats:
        tags = []
        for k, v in props.items():
            if k not in keys:
                keys.append(k)
            if v not in vals:
                vals.append(v)
            tags += [keys.index(k), vals.index(v)]
        f = _field(2, 2, b"".join(_var(t) for t in tags)) + _field(3, 0, 3) + _field(4, 2, b"".join(_var(c) for c in geom))
        body += _field(2, 2, f)
    out = _field(15, 0, 2) + _field(1, 2, name.encode())
    out += body
    for k in keys:
        out += _field(3, 2, k.encode())
    for v in vals:
        out += _field(4, 2, _field(1, 2, v.encode()))
    out += _field(5, 0, 4096)
    return _field(3, 2, out)


def _tile() -> bytes:
    """Left half water; a residential square with a school inside it; a park covering the forest; a farm."""
    return (_layer("water", [({"class": "ocean"}, _square(0, 0, 2048, 4096))])
            + _layer("landuse", [({"class": "residential", "name": "Ponsonby"}, _square(2048, 0, 3072, 1024)),
                                 ({"class": "school", "name": "Hill School"}, _square(2048, 0, 2304, 256)),
                                 ({"class": "farmland"}, _square(3072, 3072, 4096, 4096, hole=(3584, 3584, 3840, 3840)))])
            + _layer("landcover", [({"class": "wood", "subclass": "forest"}, _square(3072, 0, 4096, 1024))])
            + _layer("park", [({"class": "national_park", "name": "Big Park"}, _square(3072, 0, 4096, 2048))]))


Z, X, Y = 12, 4036, 2499  # a piece over Auckland


def test_decode_reads_polygons_and_holes():
    got = landuse.decode(_tile(), {"landuse", "water"})
    assert set(got) == {"landuse", "water"}
    res = got["landuse"][0]
    assert res["props"] == {"class": "residential", "name": "Ponsonby"} and res["extent"] == 4096
    assert res["rings"][0][:2] == [(2048, 0), (3072, 0)]
    farm = landuse.polygons(got["landuse"][2], Z, X, Y)
    assert len(farm.interiors) == 1
    assert farm.area == pytest.approx(landuse.polygons(got["landuse"][0], Z, X, Y).area * (1 - 1 / 16), rel=1e-6)


def test_kinds_of_map_classes():
    assert lu.kind_of({"class": "residential"}) == "homes"
    assert lu.kind_of({"class": "wood", "subclass": "forest"}) == "forest"
    assert lu.kind_of({"kind": "golf_course"}) == "sport"
    assert lu.kind_of({"class": "water"}) is None
    assert len(lu.KINDS) == 15


def test_tally_counts_overlaps_once_and_in_full():
    minx, miny, maxx, maxy = landuse.tile_box(Z, X, Y)
    w, s = landuse.unmerc(minx, miny)
    e, n = landuse.unmerc(maxx, maxy)
    area = landuse.box_geom((w, s, e, n))
    got = landuse.read_pieces(area, Z, fetch=lambda z, x, y: _tile() if (z, x, y) == (Z, X, Y) else b"")
    assert got["missing"] == 0
    t = landuse.tally(area, got)
    k = {r["id"]: r for r in t["kinds"]}
    whole = t["area_km2"]
    sixteenth = whole / 16
    assert t["water_km2"] == pytest.approx(whole / 2, rel=0.01)
    assert t["land_km2"] == pytest.approx(whole / 2, rel=0.01)
    assert k["homes"]["km2"] == pytest.approx(sixteenth, rel=0.02)
    # the school keeps its corner; homes keep the rest of their square
    assert k["schools"]["once_km2"] == pytest.approx(sixteenth / 16, rel=0.05)
    assert k["homes"]["once_km2"] == pytest.approx(sixteenth * 15 / 16, rel=0.02)
    # the forest keeps its square; the park keeps only what is not forest
    assert k["parks"]["km2"] == pytest.approx(2 * sixteenth, rel=0.02)
    assert k["parks"]["once_km2"] == pytest.approx(sixteenth, rel=0.02)
    assert k["farms"]["km2"] == pytest.approx(sixteenth * 15 / 16, rel=0.02)
    assert t["mapped_km2"] == pytest.approx(sixteenth * (1 + 1 + 1 + 15 / 16), rel=0.02)
    assert k["homes"]["biggest"][0]["name"] == "Ponsonby" and k["homes"]["count"] == 1
    assert k["parks"]["biggest"][0]["name"] == "Big Park"
    assert k["forest"]["made_of"] == {"wood": pytest.approx(sixteenth, rel=0.02)}


def test_tally_survives_invalid_map_shapes(monkeypatch):
    """Map tiles hold crossing rings (a bow-tie) and shapes that touch along a line; they must not stop
    the table with a TopologyException, and an overlay that still fails is retried on cleaned shapes."""
    import shapely
    from shapely.geometry import Polygon, box

    area = box(0, 0, 1000, 1000)
    bowtie = Polygon([(0, 0), (500, 500), (500, 0), (0, 500)])  # self-crossing
    homes = [(bowtie, "residential", None), (box(100, 100, 600, 600), "residential", "A")]
    parks = [(box(400, 400, 900, 900), "park", "B"), (Polygon([(0, 0), (900, 0), (900, 900), (0, 0)]), "park", None)]
    got = {"kinds": {k: [] for k in lu.KINDS}, "water": [Polygon([(0, 900), (1000, 900), (1000, 1000), (0, 900), (0, 1000)])]}
    got["kinds"]["homes"], got["kinds"]["parks"] = homes, parks
    t = landuse.tally(area, got)
    k = {r["id"]: r for r in t["kinds"]}
    assert k["homes"]["km2"] > 0 and k["parks"]["once_km2"] > 0
    assert t["mapped_km2"] <= t["area_km2"]

    real = shapely.difference
    calls = {"n": 0}

    def flaky(a, b, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise shapely.errors.GEOSException("TopologyException: side location conflict")
        return real(a, b, **kw)

    monkeypatch.setattr(shapely, "difference", flaky)
    assert landuse._overlay("difference", box(0, 0, 2, 2), box(1, 1, 3, 3)).area == pytest.approx(3)


def test_work_view_without_satellite(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    minx, miny, maxx, maxy = landuse.tile_box(Z, X, Y)
    w, s = landuse.unmerc(minx + 1, miny + 1)
    e, n = landuse.unmerc(maxx - 1, maxy - 1)
    out = landuse.work_view((w, s, e, n), fetch=lambda z, x, y: _tile() if z == Z else b"", sat=False)
    assert out["zoom"] == 14  # read closer than the piece itself: the pieces there are empty here
    assert out["kinds"][0]["id"] == "health"
    with pytest.raises(ValueError):
        landuse.work_view((100.0, -60.0, 179.0, 60.0), fetch=lambda z, x, y: b"", sat=False)


def test_unreachable_map_detail_says_so(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))

    def down(z, x, y):
        raise OSError("no network")
    with pytest.raises(RuntimeError, match="openfreemap"):
        landuse.work_view((174.7, -36.9, 174.8, -36.8), fetch=down, sat=False)


def test_satellite_counts_inside_the_box(monkeypatch):
    """Esri's picture read into kinds: a built-up top half and tree-covered bottom half."""
    import io

    from PIL import Image

    from worldmodel_api import tiles as tiles_mod

    img = np.zeros((256, 256, 4), dtype=np.uint8)
    img[:128] = (0xC4, 0x28, 0x1B, 255)  # built area
    img[128:] = (0x39, 0x7D, 0x49, 255)  # trees
    buf = io.BytesIO()
    Image.fromarray(img).save(buf, "PNG")
    monkeypatch.setattr(tiles_mod, "tile", lambda s, z, x, y, t=None: (buf.getvalue(), "image/png"))
    box = (174.70, -36.90, 174.80, -36.80)
    grid, origin, mask = landuse.sat_grid(box, 2025)
    c = landuse.sat_counts(grid, origin, mask)
    assert set(c) == {"built", "trees"}
    total = sum(c.values())
    assert total == pytest.approx(landuse.true_km2(landuse.box_geom(box)), rel=0.03)
    out = landuse.sat_years(box, "lc10")
    assert out["years"] == list(range(2017, 2026)) and {r["id"] for r in out["rows"]} == {"built", "trees"}


def _lcdb_con():
    con = duckdb.connect()
    con.execute("CREATE TABLE land_grids (grid VARCHAR, year INTEGER, band INTEGER, width INTEGER, height INTEGER, band_rows INTEGER, "
                "x0 DOUBLE, y1 DOUBLE, cell DOUBLE, crs VARCHAR, data BLOB, source_id VARCHAR, vintage VARCHAR)")
    e, n = lu.lonlat_to_nztm(174.75, -36.85)
    col, row = int((e - lu.LCDB_X0) / lu.LCDB_CELL), int((lu.LCDB_Y1 - n) / lu.LCDB_CELL)
    for year, code in ((1996, 40), (2018, 1)):
        g = np.zeros((lu.LCDB_HEIGHT, lu.LCDB_WIDTH), dtype=np.uint8)
        g[row - 10:row + 10, col - 10:col + 10] = 71
        g[row - 5:row + 5, col - 5:col + 5] = code  # 100 squares of farm, then built-up
        b = row // lu.LCDB_BAND_ROWS
        for bb in (b - 1, b, b + 1):
            part = g[bb * lu.LCDB_BAND_ROWS:(bb + 1) * lu.LCDB_BAND_ROWS]
            con.execute("INSERT INTO land_grids VALUES ('nz_lcdb', ?, ?, ?, ?, ?, ?, ?, ?, 'EPSG:2193', ?, 'nz_lcdb', 'v6')",
                        [year, bb, lu.LCDB_WIDTH, lu.LCDB_HEIGHT, lu.LCDB_BAND_ROWS, lu.LCDB_X0, lu.LCDB_Y1, lu.LCDB_CELL,
                         zlib.compress(part.tobytes())])

    def q(sql, params):
        cur = con.execute(sql, params)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    return q


def test_lcdb_over_a_box():
    q = _lcdb_con()
    out = landuse.lcdb_box(q, (174.70, -36.90, 174.80, -36.80))
    assert out["years"] == [1996, 2018]
    rows = {r["id"]: r["values"] for r in out["rows"]}
    assert rows["farms"] == [pytest.approx(4.0), 0.0]   # 100 squares of 0.04 km²
    assert rows["built"] == [0.0, pytest.approx(4.0)]
    assert rows["planted"] == [pytest.approx(12.0), pytest.approx(12.0)]
    swap = out["swaps"][0]
    assert (swap["from"], swap["to"]) == ("farms", "built") and swap["km2"] == pytest.approx(4.0)
    assert swap["lon"] == pytest.approx(174.75, abs=0.01) and swap["lat"] == pytest.approx(-36.85, abs=0.01)
    far = landuse.lcdb_box(q, (10.0, 40.0, 11.0, 41.0))
    assert far["years"] == [1996, 2018] and far.get("rows", []) == [] or far.get("note")


def test_osm_history_adds_up_tags_by_kind():
    calls = []

    def post(data):
        calls.append(data)
        if data["groupByKey"] == "landuse":
            return {"groupByResult": [
                {"groupByObject": "landuse=residential", "result": [{"value": 1e6}] * len(landuse.OSM_YEARS)},
                {"groupByObject": "landuse=garages", "result": [{"value": 5e5}] * len(landuse.OSM_YEARS)},
                {"groupByObject": "landuse=forest", "result": [{"value": 2e6}] * len(landuse.OSM_YEARS)}]}
        if data["groupByKey"] == "natural":
            return {"groupByResult": [{"groupByObject": "natural=wood", "result": [{"value": 3e6}] * len(landuse.OSM_YEARS)}]}
        return {"groupByResult": []}
    out = landuse.osm_history((174.7, -36.9, 174.8, -36.8), post=post)
    rows = {r["id"]: r["values"] for r in out["rows"]}
    assert rows["homes"][0] == pytest.approx(1.5) and rows["forest"][0] == pytest.approx(5.0)
    assert out["years"] == landuse.OSM_YEARS
    assert {c["groupByKey"] for c in calls} == {"landuse", "leisure", "natural", "amenity"}
    assert all("geometry:polygon" in c["filter"] for c in calls)


def test_parse_box():
    assert landuse.parse_box("174.1,-37.5,175.2,-36.1") == (174.1, -37.5, 175.2, -36.1)
    assert landuse.parse_box("190,-10,200,10") == (-170.0, -10.0, -160.0, 10.0)
    with pytest.raises(ValueError):
        landuse.parse_box("1,2,3")


def test_routes(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from worldmodel_api import main

    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setattr(landuse, "work_view", lambda box, progress=None, **k: {"box": list(box), "kinds": [], "land_km2": 1.0})
    c = TestClient(main.app)
    r = c.get("/api/v1/landuse/view", params={"box": "174.7,-36.9,174.8,-36.8"}).json()
    for _ in range(50):
        if r["state"] != "working":
            break
        import time
        time.sleep(0.05)
        r = c.get("/api/v1/landuse/view", params={"box": "174.7,-36.9,174.8,-36.8"}).json()
    assert r["state"] == "done" and r["land_km2"] == 1.0
    assert c.get("/api/v1/landuse/view", params={"box": "0,0,170,80"}).json()["state"] == "too_big"
    assert c.get("/api/v1/landuse/view", params={"box": "x"}).status_code == 422
    t = c.get("/api/v1/landuse/time", params={"box": "174.7,-36.9,174.8,-36.8", "src": "lcdb"}).json()
    assert t["state"] == "done" and t["years"] == [] and "nz_lcdb" in t["note"]
    sea = c.get("/api/v1/landuse/compare", params={"lon": -150, "lat": -40}).json()
    assert sea["state"] == "none"
    json.dumps(sea)


def test_country_and_region_totals(tmp_path, monkeypatch):
    """A country's totals and each region's, from one read of its pieces (here one piece, all of it inside)."""
    from shapely.geometry import box as sbox, mapping

    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    minx, miny, maxx, maxy = landuse.tile_box(Z, X, Y)
    w, s = landuse.unmerc(minx, miny)
    e, n = landuse.unmerc(maxx, maxy)
    whole = sbox(w, s, e, n)
    monkeypatch.setattr(landuse, "_countries", lambda: [("NZL", "New Zealand", whole)])
    east = {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": mapping(sbox((w + e) / 2, s, e, n)),
                                                        "properties": {"id": "NZ-AUK", "name": "Auckland"}}]}
    out = landuse.work_totals(None, "NZL", fetch=lambda z, x, y: b"", regions_fc=east)  # no water drawn: all land
    assert out["zoom"] == 10
    reg = out["regions"]["NZ-AUK"]
    assert reg["land_km2"] == pytest.approx(out["country"]["land_km2"] / 2, rel=0.02)
    assert set(reg["share"]) == set(lu.KINDS) and reg["mapped_km2"] == 0


def test_table_is_served_before_the_satellite_step(tmp_path):
    """The view's table comes back as done (with more: true) while the satellite step still runs."""
    import threading
    import time

    gate = threading.Event()

    def work(prog, early):
        early({"kinds": [], "satellite": None})
        prog(1, 4, "satellite pieces read")
        gate.wait(5)
        return {"kinds": [], "satellite": {"year": 2025}}

    path = tmp_path / "v.json"
    landuse._run("t-early", path, work)
    for _ in range(50):
        st = landuse._run("t-early", path, work)
        if st.get("more") and st.get("step"):  # the table comes first, the step's words a moment later
            break
        time.sleep(0.02)
    assert st["state"] == "done" and st["more"] and st["satellite"] is None
    assert st["step"] == "1 of 4 satellite pieces read"
    gate.set()
    for _ in range(100):
        if path.is_file():
            break
        time.sleep(0.02)
    time.sleep(0.05)
    st = landuse._run("t-early", path, work)
    assert st["state"] == "done" and "more" not in st and st["satellite"] == {"year": 2025}


def test_ready_made_new_zealand_squares(tmp_path, monkeypatch):
    """New Zealand worked out once into squares and areas, then a view added up from them."""
    from shapely.geometry import box as sbox

    from worldmodel_api import landuse_ready as ready

    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    x0, y0 = 2 * X, 2 * Y
    pair = {(x0, y0), (x0 + 1, y0)}
    a = landuse.tile_box(13, x0, y0)
    b = landuse.tile_box(13, x0 + 1, y0)
    land = sbox(a[0] + 1, a[1] + 1, b[2] - 1, b[3] - 1)
    r = ready.build(fetch=lambda z, x, y: _tile() if (z, x, y) in {(13, *p) for p in pair} else b"", land=land)
    assert r["pieces"] == 2 and ready.ready() and ready.status()["built"] == r["built"]
    w, s = landuse.unmerc(a[0] + 1, a[1] + 1)
    e, n = landuse.unmerc(b[2] - 1, b[3] - 1)
    box = (w, s, e, n)
    assert ready.covers(box)
    got = ready.view(box)
    got.pop("_bits")
    k = {row["id"]: row for row in got["kinds"]}
    sixteenth = got["area_km2"] / 32  # a sixteenth of each of the two pieces
    assert got["water_km2"] == pytest.approx(got["area_km2"] / 2, rel=0.02)
    assert k["homes"]["km2"] == pytest.approx(2 * sixteenth, rel=0.03)
    assert k["schools"]["once_km2"] == pytest.approx(2 * sixteenth / 16, rel=0.1)
    assert k["homes"]["once_km2"] == pytest.approx(2 * sixteenth * 15 / 16, rel=0.03)
    assert k["homes"]["count"] == 2 and k["homes"]["biggest"][0]["name"] == "Ponsonby"
    assert k["forest"]["made_of"]["wood"] == pytest.approx(2 * sixteenth, rel=0.03)


def test_view_uses_ready_made_squares_inside_new_zealand(tmp_path, monkeypatch):
    from worldmodel_api import landuse_ready as ready

    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setattr(ready, "ready", lambda: True)
    monkeypatch.setattr(ready, "status", lambda: {"built": "2026-12-06T00:00:00+00:00", "state": "idle"})
    called = {}

    def fake_run(key, path, work):
        called["key"] = "ready" if "work_ready" in work.__code__.co_names else "view"
        return {"state": "working", "done": 0, "of": 0}

    monkeypatch.setattr(landuse, "_run", fake_run)
    landuse.view((174.6, -37.0, 174.9, -36.8))   # wide: read from the ready-made squares
    assert called["key"].startswith("ready")
    landuse.view((174.76, -36.85, 174.77, -36.84))  # close in: read live
    assert called["key"].startswith("view")
    landuse.view((151.1, -34.0, 151.3, -33.8))  # Sydney: live
    assert called["key"].startswith("view")


def test_a_wide_view_is_too_big_at_once():
    """A Pacific-centred view of half the world used to list every zoom-14 piece (tens of millions)
    before saying it was too big, so the request ran for minutes and the page showed a 500."""
    import time

    from worldmodel_api import landuse as L

    t = time.time()
    assert L.zoom_for(L.parse_box("10,-10,215,80"), L.MAX_TILES) is None
    assert L.view(L.parse_box("10,-10,215,80"))["state"] == "too_big"
    assert L.zoom_for(L.parse_box("174.7,-36.9,174.8,-36.8"), L.MAX_TILES) == 14
    assert time.time() - t < 2
