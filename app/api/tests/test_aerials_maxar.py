"""Sharper pictures for Then and now: national aerial photos, NAIP and Maxar Open Data (index, matching places,
cutting tiles from a GeoTIFF), and where they show up (Then and now, Big events, My zones), against stand-ins."""

import io
import math
from datetime import date

import numpy as np
import pytest
from PIL import Image

from worldmodel_api import aerials, maxar, thennow, tiles
from worldmodel_contract import aerials as ca
from worldmodel_contract import thennow as tn


class Resp:
    def __init__(self, status=200, body=None, text="", content=b"", kind="application/json"):
        self.status_code, self._body, self.text, self.content = status, body, text, content
        self.headers = {"content-type": kind}

    def json(self):
        return self._body


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    aerials._years.update(layers={}, read=date.today().isoformat(), state="done")  # no background read
    maxar._state.update(index=None, state="idle", error=None, tried=0.0)
    yield tmp_path
    aerials._years.update(layers=None, read=None, state="idle", tried=0.0)
    maxar._state.update(index=None, state="idle", error=None, tried=0.0)


def tile_of(lon, lat, z):
    n = 2 ** z
    return int((lon + 180) / 360 * n), int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)


# ----------------------------------------------------------------------------- national aerial photos
NL_CAPS = """<Capabilities><Contents>
<Layer><ows:Identifier>Actueel_ortho25</ows:Identifier></Layer><Layer><ows:Identifier>2019_ortho25</ows:Identifier></Layer>
<Layer><ows:Identifier>2023_orthoHR</ows:Identifier></Layer><Layer><ows:Identifier>2023_ortho25</ows:Identifier></Layer>
</Contents></Capabilities>"""
CH_CAPS = """<Layer><ows:Identifier>ch.swisstopo.swissimage-product</ows:Identifier><Dimension><ows:Identifier>Time</ows:Identifier>
<Value>current</Value><Value>2021</Value><Value>2018</Value><Value>1998</Value></Dimension></Layer><Layer><ows:Identifier>other</ows:Identifier></Layer>"""
ES_CAPS = "<Layer><Name>pnoa-historico</Name><Layer><Name>PNOA2004</Name></Layer><Layer><Name>OLISTAT_1997_1998</Name></Layer><Layer><Name>bad name 2001</Name></Layer></Layer>"


def test_parse_caps():
    nl = ca.parse_caps("nl", NL_CAPS)
    assert [x.id for x in nl] == ["2023_orthoHR", "2023_ortho25", "2019_ortho25"]
    assert nl[0].metres == 0.08 and nl[2].year == 2019
    ch = ca.parse_caps("ch", CH_CAPS)
    assert [x.id for x in ch] == ["2021", "2018", "1998"]
    es = ca.parse_caps("es", ES_CAPS)
    assert {x.id for x in es} == {"PNOA2004", "OLISTAT_1997_1998"}
    assert next(x for x in es if x.id == "OLISTAT_1997_1998").label == "1997-1998"


def test_available_and_upstream(home):
    aerials._years["layers"] = {"nl": [vars(x) for x in ca.parse_caps("nl", NL_CAPS)], "es": [vars(x) for x in ca.parse_caps("es", ES_CAPS)]}
    rows = aerials.available(4.9, 52.37)  # Amsterdam
    ids = [r["id"] for r in rows]
    assert ids[:2] == ["air:nl:Actueel_orthoHR", "air:nl:Actueel_ortho25"] and "air:nl:2019_ortho25" in ids
    assert rows[0]["now"] and rows[0]["year"] == date.today().year
    assert aerials.available(174.7, -36.8) == [] and aerials.available(4.9, 52.37, on=False) == []
    # France: the yearly layers carry their tile matrix sets and stop at their own zoom
    fr = {r["id"]: r for r in aerials.available(2.35, 48.85)}
    assert fr["air:fr:ORTHOIMAGERY.ORTHOPHOTOS2010"]["maxzoom"] == 18 and fr["air:fr:ORTHOIMAGERY.ORTHOPHOTOS"]["maxzoom"] == 19
    u = aerials.upstream("fr", "ORTHOIMAGERY.ORTHOPHOTOS2010", 16, 33190, 22545)
    assert "TILEMATRIXSET=PM_6_18" in u and "LAYER=ORTHOIMAGERY.ORTHOPHOTOS2010" in u and "TILEROW=22545" in u and "FORMAT=image%2Fjpeg" in u
    assert aerials.upstream("fr", "ORTHOIMAGERY.ORTHOPHOTOS2010", 19, 0, 0) is None  # past its zoom
    assert aerials.upstream("fr", "ORTHOIMAGERY.ORTHOPHOTOS2010", 4, 0, 0) is None   # before its first zoom
    assert aerials.upstream("nl", "2019_ortho25", 15, 16800, 10750).endswith("/2019_ortho25/EPSG:3857/15/16800/10750.jpeg")
    assert aerials.upstream("nl", "not_listed", 15, 1, 1) is None and aerials.upstream("xx", "a", 1, 1, 1) is None
    # Spain's older flights come from its WMS, in Web Mercator boxes
    w = aerials.upstream("es", "PNOA2004", 10, 500, 390)
    assert "pnoa-historico" in w and "LAYERS=PNOA2004" in w and "BBOX=" in w
    assert "pnoa-ma" in aerials.upstream("es", "OI.OrthoimageCoverage", 10, 500, 390)


def test_years_read_from_services(home, monkeypatch):
    got = aerials._read_caps(get=lambda u: Resp(text=NL_CAPS if "pdok" in u else CH_CAPS if "geo.admin" in u else "", status=200 if "ign" not in u else 503))
    assert [r["id"] for r in got["nl"]] == ["2023_orthoHR", "2023_ortho25", "2019_ortho25"] and "es" not in got and len(got["ch"]) == 3


def test_tile_set_reads_aerials(home, monkeypatch):
    seen = []

    class H:
        def get(self, url, **k):
            seen.append(url)
            return Resp(content=b"\xff\xd8jpeg", kind="image/jpeg")
    monkeypatch.setattr(tiles, "_http", lambda: H())
    assert tiles.tile("airphoto", 15, 16800, 10750, "nl:Actueel_ortho25") == (b"\xff\xd8jpeg", "image/jpeg")
    assert "Actueel_ortho25" in seen[-1]
    assert tiles.tile("airphoto", 15, 16800, 10750, "nl:../../etc") is None
    assert tiles.tile("naip", 16, 1, 1, "tx_m_2609719_se_14_060_20201217") is not None and "item=tx_m_2609719" in seen[-1]
    assert tiles.tile("naip", 19, 1, 1, "tx_m_2609719_se_14_060_20201217") is None  # past NAIP's zoom


def test_naip_one_per_year(home):
    feats = [{"id": "tx_m_1_20221005", "properties": {"datetime": "2022-10-05T00:00:00Z", "gsd": 0.6}},
             {"id": "tx_m_2_20220901", "properties": {"datetime": "2022-09-01T00:00:00Z", "gsd": 0.6}},
             {"id": "tx_m_3_20200601", "properties": {"datetime": "2020-06-01T00:00:00Z", "gsd": 0.6}},
             {"id": "BAD ID", "properties": {"datetime": "2018-06-01T00:00:00Z"}}]
    got = aerials.naip(-97.7, 30.3, post=lambda u, j: Resp(body={"features": feats}))
    assert [g["id"] for g in got] == ["naip:tx_m_1_20221005", "naip:tx_m_3_20200601"]
    assert aerials.naip(174.7, -36.8, post=lambda u, j: 1 / 0) == []  # outside the USA: not asked


def test_resolve_for_ai(home):
    t = thennow.resolve("air:nl:Actueel_ortho25", 4.9, 52.37)
    assert t[0] == "airphoto" and t[1] == "nl:Actueel_ortho25" and "Netherlands" in t[2]
    assert thennow.resolve("naip:tx_m_1_20221005", -97.7, 30.3)[:2] == ("naip", "tx_m_1_20221005")
    with pytest.raises(ValueError):
        thennow.resolve("air:nl:nope", 4.9, 52.37)
    assert tn.ai_ok("air:x") and tn.ai_ok("maxar:x") and not tn.ai_ok("esri:now")


# ----------------------------------------------------------------------------- Maxar Open Data
ROOT = ca.MAXAR_ROOT


def fake_maxar(events=("Quake-X-2025",)):
    pages = {ROOT + "catalog.json": {"links": [{"rel": "child", "href": f"./{e}/collection.json"} for e in events]}}
    for e in events:
        pages[f"{ROOT}{e}/collection.json"] = {"id": e, "title": e.replace("-", " "), "description": "A big quake.",
                                                "links": [{"rel": "child", "href": "./ard/acquisition_collections/1040010051B60600_collection.json"},
                                                          {"rel": "child", "href": "./ard/acquisition_collections/10300100DE4D9300_collection.json"}]}
        # before: two squares, boxes with the whole picture's first
        pages[f"{ROOT}{e}/ard/acquisition_collections/10300100DE4D9300_collection.json"] = {
            "id": "10300100DE4D9300", "extent": {"spatial": {"bbox": [[10.0, 10.0, 10.2, 10.1], [10.0, 10.0, 10.1, 10.1], [10.1, 10.0, 10.2, 10.1]]},
                                                 "temporal": {"interval": [["2025-01-01 10:00:00Z", "2025-01-01 10:00:01Z"]]}},
            "links": [{"rel": "item", "href": "../32/120/2025-01-01/10300100DE4D9300.json"}, {"rel": "item", "href": "../32/121/2025-01-01/10300100DE4D9300.json"}]}
        # after: boxes missing, so each square's own file is read
        pages[f"{ROOT}{e}/ard/acquisition_collections/1040010051B60600_collection.json"] = {
            "id": "1040010051B60600", "extent": {"spatial": {"bbox": [[10.0, 10.0, 10.1, 10.1]]}, "temporal": {"interval": [["2025-03-02 10:00:00Z", None]]}},
            "links": [{"rel": "item", "href": "../32/120/2025-03-02/1040010051B60600.json"}, {"rel": "item", "href": "../32/121/2025-03-02/1040010051B60600.json"}]}
        for q, box in (("120", [10.0, 10.0, 10.1, 10.1]), ("121", [10.1, 10.0, 10.2, 10.1])):
            pages[f"{ROOT}{e}/ard/32/{q}/2025-03-02/1040010051B60600.json"] = {"bbox": box, "assets": {"visual": {"href": "./1040010051B60600-visual.tif"}}}
    return lambda url: Resp(body=pages[url]) if url in pages else Resp(404)


def test_index_reads_events_and_marks_new(home):
    get = fake_maxar()
    idx = maxar.refresh(get, today=date(2026, 12, 1), saved={})
    ev = idx["events"]["Quake-X-2025"]
    assert ev["first_seen"] is None and idx["new"] == []  # the first read is not "new"
    assert [p["id"] for p in ev["pictures"]] == ["10300100DE4D9300", "1040010051B60600"]
    before, after = ev["pictures"]
    assert before["squares"] == [["Quake-X-2025/ard/32/120/2025-01-01/10300100DE4D9300-visual.tif", [10.0, 10.0, 10.1, 10.1]],
                                 ["Quake-X-2025/ard/32/121/2025-01-01/10300100DE4D9300-visual.tif", [10.1, 10.0, 10.2, 10.1]]]
    assert after["squares"][1] == ["Quake-X-2025/ard/32/121/2025-03-02/1040010051B60600-visual.tif", [10.1, 10.0, 10.2, 10.1]]
    assert before["sat"] == "WorldView-2" and after["sat"] == "WorldView-3" and ev["box"] == [10.0, 10.0, 10.2, 10.1]
    # the next day a new event comes out: it is marked new, the old one is not read again
    idx2 = maxar.refresh(fake_maxar(("Quake-X-2025", "Flood-Y-2026")), today=date(2026, 12, 2), saved=idx)
    assert idx2["new"] == ["Flood-Y-2026"] and idx2["events"]["Flood-Y-2026"]["first_seen"] == "2026-12-02"
    rows = maxar.events_list(idx2, today=date(2026, 12, 3))
    assert rows[0]["id"] == "Flood-Y-2026" and rows[0]["new"] and not rows[1]["new"]


def test_at_box_and_event(home):
    idx = maxar.refresh(fake_maxar(), today=date(2026, 12, 1), saved={})
    got = maxar.at(10.15, 10.05, idx=idx)
    assert [g["id"] for g in got] == ["maxar:Quake-X-2025/10300100DE4D9300", "maxar:Quake-X-2025/1040010051B60600"]
    assert maxar.at(50, 50, idx=idx) == []
    pics = maxar.for_event(10.15, 10.05, "2025-02-01", idx=idx)
    assert [(p["side"], p["kind"]) for p in pics] == [("before", "maxar"), ("after", "maxar")]
    assert maxar.for_event(10.15, 10.05, "2020-01-01", idx=idx) == []  # years before: not this event's
    assert maxar.in_box(10.05, 10.02, 10.06, 10.03, idx=idx)[0]["squares"] == 2


def make_tif(path, lon, lat, colour=(200, 100, 50)):
    """A small 0.5 m RGB GeoTIFF in UTM round a point, like one of Maxar's squares."""
    import rasterio
    from rasterio.transform import from_origin
    from rasterio.warp import transform

    zone = int((lon + 180) // 6) + 1
    crs = f"EPSG:{32600 + zone if lat >= 0 else 32700 + zone}"
    xs, ys = transform("EPSG:4326", crs, [lon], [lat])
    a = np.zeros((3, 400, 400), np.uint8)
    for i, c in enumerate(colour):
        a[i, 50:350, 50:350] = c   # a coloured square with an empty (0) border
    with rasterio.open(path, "w", driver="GTiff", width=400, height=400, count=3, dtype="uint8", crs=crs,
                       transform=from_origin(xs[0] - 100, ys[0] + 100, 0.5, 0.5)) as dst:
        dst.write(a)


def test_render_and_tile(home, tmp_path):
    f = tmp_path / "sq.tif"
    make_tif(f, 174.70, -36.74)
    x, y = tile_of(174.70, -36.74, 19)
    arr, failed = maxar.render([str(f)], 19, x, y)
    assert failed == 0 and arr.shape == (256, 256, 4)
    inside = arr[arr[..., 3] == 255]
    assert len(inside) > 1000 and abs(int(inside[:, 0].mean()) - 200) < 5 and abs(int(inside[:, 2].mean()) - 50) < 5
    assert maxar.render([str(f)], 19, x + 50, y)[0] is None  # far away: nothing
    arr2, failed2 = maxar.render([str(tmp_path / "missing.tif")], 19, x, y)
    assert arr2 is None and failed2 == 1
    # through tile(): cut once, then read from the kept copy; nothing there is remembered as empty
    idx = {"events": {"Ev-1": {"id": "Ev-1", "pictures": [{"id": "1040010051B60600", "when": "2025-03-02T00:00:00", "sat": "WorldView-3",
                                                         "box": [174.69, -36.75, 174.71, -36.73], "squares": [["Ev-1/a.tif", [174.69, -36.75, 174.71, -36.73]]]}]}}}
    calls = []

    def read(paths, z, tx, ty):
        calls.append(paths)
        assert paths == ["/vsicurl/" + ROOT + "Ev-1/a.tif"]
        return maxar.render([str(f)], z, tx, ty)
    got = maxar.tile("Ev-1/1040010051B60600", 19, x, y, idx=idx, read=read)
    assert got[1] == "image/png" and Image.open(io.BytesIO(got[0])).mode == "RGBA"
    assert maxar.tile("Ev-1/1040010051B60600", 19, x, y, idx=idx, read=read)[0] == got[0] and len(calls) == 1
    assert maxar.tile("Ev-1/1040010051B60600", 10, 0, 0, idx=idx, read=read) is None  # too far out
    assert maxar.tile("../x/1040010051B60600", 19, x, y, idx=idx, read=read) is None
    # a failed read is not remembered
    bad = lambda paths, z, tx, ty: (None, 1)  # noqa: E731
    assert maxar.tile("Ev-1/1040010051B60600", 18, x // 2, y // 2, idx=idx, read=bad) is None
    assert not maxar._tile_path("Ev-1/1040010051B60600", 18, x // 2, y // 2).exists()


def test_event_pictures_and_zone_report(home, monkeypatch):
    from worldmodel_api import bigevents, disasters, zonewatch

    idx = maxar.refresh(fake_maxar(), today=date(2026, 12, 1), saved={})
    maxar._state.update(index={**idx, "checked": "2999-01-01T00:00:00+00:00"})
    assert disasters.tile_url("maxar:Quake-X-2025/1040010051B60600", 0, 0, 0) == ("", 20)
    with pytest.raises(ValueError):
        disasters.tile_url("maxar:../../x", 0, 0, 0)
    pics = maxar.for_event(10.15, 10.05, "2025-02-01")
    b, a = bigevents.maxar_pair([{"side": "before", "kind": "sentinel-2", "id": "s2:x", "when": "2025-01-30"}, *pics])
    assert b["id"].endswith("10300100DE4D9300") and a["id"].endswith("1040010051B60600")
    assert bigevents.changes({"pictures": []}, {"pictures": pics})[0].startswith("Maxar released 2 sharp pictures")
    # a zone over the place: every Maxar picture at the first check, then only new ones
    z = {"id": "z1", "bbox": [10.05, 10.02, 10.15, 10.08], "centre": [10.1, 10.05]}
    st: dict = {}
    first = zonewatch._maxar_new(z, st)
    assert len(first) == 2 and zonewatch._maxar_new(z, st) == []
    # Then and now lists them with the rest
    d = thennow.dates(10.15, 10.05)
    assert [m["id"] for m in d["maxar"]] == [p["id"] for p in pics] and d["aerials"] == []


def test_maxar_map_layer(home):
    """The map layer "New Maxar and Planet pictures": a box per event, new ones marked, read from the kept index only."""
    from datetime import UTC, datetime

    from fastapi.testclient import TestClient

    from worldmodel_api.main import app

    idx = maxar.refresh(fake_maxar(("Quake-X-2025", "Flood-Y-2026")), today=date.today(), saved=maxar.refresh(fake_maxar(), today=date.today(), saved={}))
    idx["checked"] = datetime.now(UTC).isoformat()  # fresh: no background read
    maxar._state["index"] = idx
    feats = TestClient(app).get("/api/v1/watch/maxar-layer").json()["features"]
    by = {f["properties"]["id"]: f for f in feats}
    assert set(by) == {"Quake-X-2025", "Flood-Y-2026"} and by["Flood-Y-2026"]["properties"]["new"] and not by["Quake-X-2025"]["properties"]["new"]
    assert by["Quake-X-2025"]["geometry"]["coordinates"][0][0] == [10.0, 10.0] and by["Quake-X-2025"]["properties"]["lon"] == 10.1


# ----------------------------------------------------------------------------- Vantor (Maxar's new name) and ICEYE radar
VR, IR, PR = ca.VANTOR_ROOT, ca.ICEYE_ROOT, ca.PLANET_ROOT


def fake_all(vantor_items=1, iceye=True):
    """Maxar's old store with one event, Vantor's with one 2026 event, and ICEYE's list of radar pictures."""
    maxar_get = fake_maxar()
    ev = "Tibet-Earthquake-Oct-2026"
    items = [f"B04000110103401{i}" for i in range(vantor_items)]
    pages = {VR + "catalog.json": {"links": [{"rel": "child", "href": f"{VR}{ev}/collection.json"}]},
             f"{VR}{ev}/collection.json": {"id": ev, "title": ev, "description": "A 7.0 quake.",
                                           "links": [{"rel": "item", "href": f"{VR}{ev}/{i}.json"} for i in items]}}
    for n, i in enumerate(items):
        pages[f"{VR}{ev}/{i}.json"] = {"id": i, "bbox": [92.0, 31.3, 92.2, 31.5],
                                       "properties": {"datetime": f"2026-10-2{n + 1}T04:41:54Z", "vehicle_name": "WV03", "pan_gsd": 0.31, "phase": "post"},
                                       "assets": {"visual": {"href": f"{VR}{ev}/{i}.tif"}}}
    if iceye:
        feats = []
        for name, box in (("ICEYE_AAAAAA_20260107T093022Z_8314010_X50_SLED", 0.04), ("ICEYE_BBBBBB_20251107T143434Z_6945372_X55_SC", 4.0)):
            w, s = 174.7, -36.9
            feats.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [[[w, s], [w + box, s], [w + box, s + box], [w, s + box], [w, s]]]},
                          "properties": {"id": name, "datetime": "2026-01-07T09:30:22Z", "platform": "ICEYE-X50", "href": f"{IR}stac-items/x/{name}.json",
                                         "thumbnail": f"{IR}data/dwell/{name}/{name}_THM.png"}})
        pages[ca.ICEYE_LIST] = {"features": feats}

    def get(url):
        if url in pages:
            return Resp(body=pages[url])
        return maxar_get(url)
    return get


def test_vantor_and_iceye_index(home):
    idx = maxar.refresh(fake_all(), today=date(2026, 12, 1), saved={})
    ev = idx["events"]["Tibet-Earthquake-Oct-2026"]
    assert ev["store"] == "vantor" and ev["pictures"][0]["sat"] == "WorldView-3" and ev["pictures"][0]["metres"] == 0.31
    assert ev["pictures"][0]["squares"] == [[f"{VR}Tibet-Earthquake-Oct-2026/B040001101034010.tif", [92.0, 31.3, 92.2, 31.5]]]
    assert idx["events"]["Quake-X-2025"]["store"] == "maxar"
    ic = idx["events"][ca.ICEYE_EVENT]
    assert [p["id"] for p in ic["pictures"]] == ["ICEYE_AAAAAA_20260107T093022Z_8314010_X50_SLED"]  # the wide scan picture is left out
    p = ic["pictures"][0]
    assert p["squares"][0][0].endswith("_QLK.tif") and 0.5 < p["metres"] < 1.5 and 16 <= p["maxzoom"] <= 18
    # events list: Maxar and Vantor, not ICEYE; Vantor's page points at Vantor's store
    rows = {r["id"]: r for r in maxar.events_list(idx, today=date(2026, 12, 2))}
    assert set(rows) == {"Quake-X-2025", "Tibet-Earthquake-Oct-2026"} and "vantor-opendata" in rows["Tibet-Earthquake-Oct-2026"]["page"]
    # the next day Vantor adds a picture to the recent event: read again, the new picture marked new, the event keeps its date
    idx2 = maxar.refresh(fake_all(vantor_items=2), today=date(2026, 12, 2), saved=idx)
    pics = idx2["events"]["Tibet-Earthquake-Oct-2026"]["pictures"]
    assert len(pics) == 2 and pics[1]["first_seen"] == "2026-12-02" and idx2["new"] == []
    # Then and now rows say who and how sharp; radar is marked and not offered to the local AI
    vrow = maxar.at(92.1, 31.4, idx=idx2)[0]
    assert vrow["who"] == "Vantor" and vrow["attribution"].startswith("Vantor") and not vrow["radar"]
    irow = maxar.at(174.72, -36.88, idx=idx2)[0]
    assert irow["radar"] and irow["store"] == "iceye" and irow["maxzoom"] == p["maxzoom"]
    ep = maxar.for_event(174.72, -36.88, "2026-01-01", idx=idx2)[0]
    assert ep["radar"] and not ep["ai"] and "ICEYE radar" in ep["label"]
    assert maxar.describe(f"{ca.ICEYE_EVENT}/{p['id']}", idx2).startswith("ICEYE radar picture of 2026-01-07")


def test_one_store_down_keeps_the_others(home):
    def only_maxar(url):
        return Resp(503) if url.startswith((VR, IR, PR)) else fake_maxar()(url)
    idx = maxar.refresh(only_maxar, today=date(2026, 12, 1), saved={})
    assert "Quake-X-2025" in idx["events"] and len(idx["errors"]) == 3
    with pytest.raises(RuntimeError):
        maxar.refresh(lambda url: Resp(503), today=date(2026, 12, 1), saved={})
    # Vantor's list unreadable for a day does not mark its events as gone
    idx = maxar.refresh(fake_all(), today=date(2026, 12, 1), saved={})
    idx2 = maxar.refresh(lambda url: Resp(503) if url.startswith(VR) else fake_all()(url), today=date(2026, 12, 2), saved=idx)
    assert not idx2["events"]["Tibet-Earthquake-Oct-2026"].get("gone")


def test_src_ok_and_file_urls():
    assert ca.maxar_src_ok(f"{ca.ICEYE_EVENT}/ICEYE_AAAAAA_20260107T093022Z_8314010_X50_SLED")
    assert not ca.maxar_src_ok(f"{ca.ICEYE_EVENT}/../../etc") and not ca.maxar_src_ok("Ev-1/ICEYE_AAAAAA_2026")
    assert maxar._file_url("Ev/a.tif") == ca.MAXAR_ROOT + "Ev/a.tif"
    assert maxar._file_url(VR + "Ev/B04.tif") == VR + "Ev/B04.tif"
    assert maxar._file_url("https://example.com/x.tif") is None and maxar._file_url(VR + "../x.tif") is None


def test_render_radar_placed_by_control_points(home, tmp_path):
    """A one-band 8-bit picture placed only by ground control points (like ICEYE's quick-looks) comes out grey, in place."""
    import rasterio
    from rasterio.control import GroundControlPoint

    lon, lat = 174.70, -36.74
    d = 0.004
    a = np.zeros((1, 400, 400), np.uint8)
    a[0, 50:350, 50:350] = 120
    gcps = [GroundControlPoint(row=r, col=c, x=lon - d + 2 * d * c / 400, y=lat + d - 2 * d * r / 400) for r in (0, 200, 400) for c in (0, 200, 400)]
    f = tmp_path / "radar.tif"
    with rasterio.open(f, "w", driver="GTiff", width=400, height=400, count=1, dtype="uint8") as dst:
        dst.write(a)
        dst.gcps = (gcps, "EPSG:4326")
    x, y = tile_of(lon, lat, 17)
    arr, failed = maxar.render([str(f)], 17, x, y)
    assert failed == 0 and arr is not None
    inside = arr[arr[..., 3] == 255]
    assert len(inside) > 1000 and abs(int(inside[:, 0].mean()) - 120) < 5 and (inside[:, 0] == inside[:, 2]).all()
    assert maxar.render([str(f)], 17, x + 40, y)[0] is None


# ----------------------------------------------------------------------------- Planet's disaster pictures
PE = "dar-es-salaam-floods-2026-12-15"


def fake_planet(extra=(), broken=(), others=None):
    """Planet's catalogue: one event, a picture straight in it and more in a catalogue inside; links use Planet's site."""
    def item(acq, day, sat, gsd, polys, cloud=5, when=True):
        return {"id": acq, "geometry": {"type": "MultiPolygon", "coordinates": [[[[w, s], [e, s], [e, n], [w, n], [w, s]]] for w, s, e, n in polys]},
                "properties": {"datetime": f"{day}T07:00:00.5Z" if when else None, "constellation": sat, "gsd": gsd, "eo:cloud_cover": cloud},
                "assets": {"visual": {"href": f"./{acq}_visual.tif"}}}
    a, b, far = (39.20, -6.80, 39.22, -6.78), (39.21, -6.80, 39.23, -6.78), (39.40, -6.80, 39.42, -6.78)
    inside = {"20261207_070000_01_3001": item("20261207_070000_01_3001", "2026-12-07", "pelican", 0.6, [a]),
              "20261216_070000_01_3001": item("20261216_070000_01_3001", "2026-12-16", "planetscope", 3.7, [a]),
              "20261218_070000_01_3001": item("20261218_070000_01_3001", "2026-12-18", "pelican", 0.6, [b, far]),
              "20261219_070000_01_3001": item("20261219_070000_01_3001", "2026-12-19", "pelican", 0.6, [a], cloud=95),
              "564-1065": item("564-1065", "2026-08-16", None, 4.8, [a])}
    for acq in extra:
        inside[acq] = item(acq, f"{acq[:4]}-{acq[4:6]}-{acq[6:8]}", "skysat", 0.75, [a])
    pages = {ca.PLANET_CATALOG: {"links": [{"rel": "child", "href": f"./{PE}/catalog.json"}]},
             f"{PR}{PE}/catalog.json": {"title": "Planet Crisis Response \u2014 Floods, Dar es Salaam", "description": "Floods.",
                                        "links": [{"rel": "root", "href": "../catalog.json"},
                                                  {"rel": "child", "href": f"{ca.PLANET_SITE}{PE}/post/catalog.json"},
                                                  {"rel": "child", "href": "https://example.com/elsewhere/catalog.json"},
                                                  {"rel": "item", "href": "./top/20261121_070000_ssc9_u0001.json"}]},
             f"{PR}{PE}/top/20261121_070000_ssc9_u0001.json": item("20261121_070000_ssc9_u0001", "2026-11-21", "skysat", 0.7, [a]),
             f"{PR}{PE}/post/catalog.json": {"links": [{"rel": "item", "href": f"./{k}/{k}.json"} for k in inside]}}
    pages.update({f"{PR}{PE}/post/{k}/{k}.json": v for k, v in inside.items() if k not in broken})
    return lambda url: Resp(body=pages[url]) if url in pages else others(url) if others else Resp(503)


def test_planet_index(home):
    from worldmodel_api import bigevents

    idx = maxar.refresh(fake_planet(), today=date(2026, 12, 20), saved={"events": {"old": {"id": "old", "pictures": []}}})
    ev = idx["events"][PE]
    assert ev["store"] == "planet" and ev["title"] == "Floods, Dar es Salaam" and idx["new"] == [PE] and "partial" not in ev
    # the mosaic and the cloudy picture are left out; the catalogue inside is read
    assert [p["id"][:8] for p in ev["pictures"]] == ["20261121", "20261207", "20261216", "20261218"]
    sky, _, scope, two = ev["pictures"]
    assert sky["squares"][0][0] == f"{PR}{PE}/top/20261121_070000_ssc9_u0001_visual.tif" and (sky["sat"], sky["maxzoom"]) == ("SkySat", 19)
    assert (scope["sat"], scope["metres"], scope["maxzoom"]) == ("PlanetScope", 3.7, 16)
    assert len(two["squares"]) == 2 and all(ca.maxar_src_ok(f"{PE}/{p['id']}") and maxar._file_url(p["squares"][0][0]) for p in ev["pictures"])
    # a place between the two parts of a clipped picture is not covered by it
    assert maxar.at(39.30, -6.79, idx=idx) == [] and len(maxar.at(39.41, -6.79, idx=idx)) == 1
    row = maxar.events_list(idx, today=date(2026, 12, 21))[0]
    assert row["who"] == "Planet" and row["new"] and row["page"] == f"https://source.coop/planet/disasterdata/{PE}"
    # Big events pairs the sharp pictures, though a 3 m one came first after the flood
    pics = maxar.for_event(39.215, -6.79, "2026-12-15", idx=idx)
    b, a = bigevents.maxar_pair(pics)
    assert (b["when"], a["when"]) == ("2026-12-07", "2026-12-18") and "Planet Pelican, about 60 cm" in a["label"] and a["ai"]
    assert bigevents.changes({"pictures": []}, {"pictures": pics})[0].startswith("Planet released 4 sharp pictures")


def test_planet_reads_again(home):
    # a picture that could not be read: the event is read again, even long after
    idx = maxar.refresh(fake_planet(broken=("20261218_070000_01_3001",)), today=date(2026, 12, 20), saved={})
    assert idx["events"][PE]["partial"] and len(idx["events"][PE]["pictures"]) == 3
    idx = maxar.refresh(fake_planet(), today=date(2027, 6, 1), saved=idx)
    assert "partial" not in idx["events"][PE] and len(idx["events"][PE]["pictures"]) == 4
    # an old, whole event is left alone; a recent one picks up added pictures
    more = fake_planet(extra=("20261220_070000_ssc9_u0001",))
    assert len(maxar.refresh(more, today=date(2027, 6, 2), saved=idx)["events"][PE]["pictures"]) == 4
    got = maxar.refresh(more, today=date(2026, 12, 22), saved=idx)["events"][PE]["pictures"]
    assert len(got) == 5 and got[-1]["first_seen"] == "2026-12-22"
    # Planet's list unreadable for a day does not mark its events as gone
    assert not maxar.refresh(fake_maxar(), today=date(2026, 12, 23), saved=idx)["events"][PE].get("gone")


def test_ai_picture_stops_at_the_pictures_own_zoom(home, monkeypatch):
    from worldmodel_api import spotting

    idx = maxar.refresh(fake_planet(), today=date(2026, 12, 20), saved={})
    maxar._state.update(index={**idx, "checked": "2999-01-01T00:00:00+00:00"})
    asked = []
    monkeypatch.setattr(spotting, "picture", lambda lon, lat, z, *a, **k: asked.append(z))
    for acq in ("20261216_070000_01_3001", "20261218_070000_01_3001"):
        with pytest.raises(RuntimeError):
            thennow.pair(39.215, -6.79, 18, f"maxar:{PE}/{acq}", f"maxar:{PE}/{acq}")
    assert asked == [16, 18]
