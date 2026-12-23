"""Satellite watches on land: building and bare-ground patches from yearly land cover, LINZ counts,
and field watch (Sentinel-2 greenness through Planetary Computer)."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

from worldmodel_api import fieldwatch, landwatch
from worldmodel_contract.spotting import KINDS

B, R, G, C = KINDS.index("built"), KINDS.index("bare"), KINDS.index("grass"), KINDS.index("crops")
YEARS = len(landwatch._years())


def _stack():
    st = np.full((YEARS, 256, 256), G, dtype=np.int16)
    st[3:, 20:80, 20:80] = B          # built from the 4th year on: about 3,600 pixels
    st[:, 150:200, 150:200] = B       # built-up all along, gone from the 6th year
    st[5:, 150:200, 150:200] = C
    st[-2:, 100:130, 200:240] = R     # bare only in the last two years
    st[-1, 5, 5] = B                  # a speck: dropped
    return st


def test_classify_and_patches():
    st = _stack()
    kind, since = landwatch.classify(st)
    assert kind[50, 50] == 1 and since[50, 50] == 3
    assert kind[170, 170] == 2 and kind[110, 210] == 3
    assert kind[5, 5] == 0
    ps, built = landwatch.patches_in_square(13, 7900, 5040, st)
    kinds = sorted(p["kind"] for p in ps)
    assert kinds == ["bare", "built", "gone"]
    new = next(p for p in ps if p["kind"] == "built")
    assert new["year"] == landwatch._years()[3] and new["years_held"] == YEARS - 3 and new["was"] == "grass"
    assert new["confidence"] == "high" and "held in the last" in new["reasons"]
    bare = next(p for p in ps if p["kind"] == "bare")
    assert bare["years_held"] == 2 and bare["confidence"] in ("low", "medium")
    assert len(built) == YEARS and built[-1] < built[0] + 1e9 and built[4] > built[0] - 1  # hectares a year


def test_label_joins_diagonals():
    m = np.zeros((5, 5), dtype=bool)
    m[0, 0] = m[1, 1] = m[4, 4] = True
    lab, n = landwatch.label(m)
    assert n == 2 and lab[0, 0] == lab[1, 1] != lab[4, 4]


def test_area_and_layer(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setattr(landwatch, "year_stack", lambda z, x, y, fetch=None: _stack())
    lon, lat = 172.38, -43.59
    out = landwatch.area(lon - 0.01, lat - 0.01, lon + 0.01, lat + 0.01)
    assert out["read"] >= 1 and out["years"][0]["added_ha"] is None and len(out["years"]) == YEARS
    with pytest.raises(ValueError):
        landwatch.area(170, -45, 175, -40)
    assert landwatch.look(170, -45, 175, -40)["state"] == "too_big"


def test_linz_counts(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("LINZ_DATA_API_KEY", "k")

    class Resp:
        status_code = 200

        def __init__(self, n):
            self.text = f'<wfs:FeatureCollection numberMatched="{n}" numberReturned="0"/>'

    asked = []

    def get(url, params):
        asked.append(params["cql_filter"])
        return Resp(10 if "last_modified" in params["cql_filter"] else 1000)

    monkeypatch.setattr(landwatch, "NZ_DISTRICTS", ("Selwyn District", "Napier City"))
    landwatch.linz_refresh(get=get, today=date(2025, 11, 1), pause=0)
    monkeypatch.setattr(landwatch, "NZ_DISTRICTS", ("Selwyn District",))
    get2 = lambda url, params: Resp(10 if "last_modified" in params["cql_filter"] else 1100)  # noqa: E731
    landwatch.linz_refresh(get=get2, today=date(2026, 11, 1), pause=0)
    t = landwatch.linz_table()
    sel = next(r for r in t["rows"] if r["district"] == "Selwyn District")
    assert sel["total"] == 1100 and sel["year_ago"] == 1000 and sel["growth"] == 100 and sel["changed_12m"] == 10
    assert "territorial_authority='Selwyn District'" in asked[0]
    monkeypatch.delenv("LINZ_DATA_API_KEY")
    with pytest.raises(PermissionError):
        landwatch.linz_count("Selwyn District")


# ----------------------------------------------------------------------------- field watch
class P:
    def __init__(self, status, body):
        self.status_code, self._b = status, body

    def json(self):
        return self._b


def _fake_post(today: date, bare_now: bool):
    def post(url, body, params):
        if url == fieldwatch.PC_STAC:
            a, b = body["datetime"].split("/")
            d0, d1 = date.fromisoformat(a), date.fromisoformat(b[:10])
            feats, d = [], d0
            while d <= d1:
                feats.append({"id": f"S2_{d.isoformat()}", "properties": {"datetime": f"{d.isoformat()}T22:00:00Z", "eo:cloud_cover": 5}})
                d += timedelta(days=5)
            return P(200, {"features": feats, "links": []})
        item = params["item"]
        day = date.fromisoformat(item[3:])
        if params.get("assets") == "SCL":
            cloudy = day.toordinal() % 7 == 0
            return P(200, {"properties": {"statistics": {"SCL_b1": {"histogram": [[90, 10], [8 if cloudy else 4, 5]]}}}})
        recent = day >= today - timedelta(days=60)
        v = 0.2 if (bare_now and recent) else 0.7
        return P(200, {"properties": {"statistics": {"(B08-B04)/(B08+B04)": {"mean": v, "std": 0.05}}}})
    return post


def test_field_add_and_flags(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    f = fieldwatch.add_field("Paddock", lon=171.75, lat=-43.93, metres=200)
    assert 3.5 < f["ha"] < 4.5 and fieldwatch.valid_id(f["id"])
    with pytest.raises(ValueError):
        fieldwatch.add_field("One too many", lon=1, lat=1, limit=1)
    today = date(2026, 11, 30)
    data = fieldwatch.check_field(f, post=_fake_post(today, bare_now=True), today=today, pause=0)
    assert data["rows"] and any(r["ndvi"] is None for r in data["rows"].values())  # cloudy ones kept without a reading
    fl = fieldwatch.flags(list(data["rows"].values()), today)
    assert fl["years_past"] >= 2 and fl["clear"] > 30
    flag = next(x for x in fl["flags"] if x["flag"] == "bare")
    assert flag["confidence"] == "high" and "under 0.3" in flag["reasons"]
    again = fieldwatch.check_field(f, post=_fake_post(today, bare_now=True), today=today, pause=0)  # nothing new to read
    assert len(again["rows"]) == len(data["rows"])
    ov = fieldwatch.overview(today)
    assert ov["fields"][0]["flags"][0]["flag"] == "bare"
    assert fieldwatch.remove_field(f["id"]) and not fieldwatch.fields()


def test_field_usual_wraps_year_end():
    past = [("2024-12-28", 0.6), ("2025-01-03", 0.62), ("2024-07-01", 0.1)]
    assert fieldwatch.usual(past, "2026-01-01") == pytest.approx(0.61)
    assert fieldwatch.usual(past, "2026-04-01") is None


def test_routes(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    from fastapi.testclient import TestClient

    from worldmodel_api.main import app

    monkeypatch.setattr(fieldwatch, "check_due", lambda force_id=None, every_days=5: True)
    c = TestClient(app)
    r = c.post("/api/v1/watch/fields", json={"name": "Home paddock", "lon": 171.75, "lat": -43.93, "metres": 100})
    assert r.status_code == 200, r.text
    fid = r.json()["id"]
    assert c.get("/api/v1/watch/fields").json()["fields"][0]["name"] == "Home paddock"
    assert c.get(f"/api/v1/watch/fields/{fid}").json()["line"] == []
    assert c.get("/api/v1/watch/fields-layer").json()["features"][0]["properties"]["colour"] == "#868e96"
    assert c.get("/api/v1/watch/fields/nothex").status_code == 404
    assert c.post("/api/v1/watch/marks", json={"kind": "built", "id": "built-13-1-2-3-4", "mark": "yes"}).status_code == 200
    assert c.post("/api/v1/watch/marks", json={"kind": "nonsense", "id": "x", "mark": "yes"}).status_code == 422
    assert c.delete(f"/api/v1/watch/fields/{fid}").status_code == 200
    assert c.get("/api/v1/watch/land/layer", params={"west": 0, "south": 0, "east": 1, "north": 1}).json()["features"] == []


def test_field_read_several_pictures_at_a_time_gives_the_same_rows(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    today = date(2026, 11, 30)
    a = fieldwatch.add_field("One at a time", lon=171.75, lat=-43.93, metres=200)
    b = fieldwatch.add_field("Three at a time", lon=171.75, lat=-43.93, metres=200)
    one = fieldwatch.check_field(a, post=_fake_post(today, bare_now=True), today=today, pause=0)
    three = fieldwatch.check_field(b, post=_fake_post(today, bare_now=True), today=today, pause=0, workers=3)
    assert one["rows"] == three["rows"] and len(three["rows"]) > 10
