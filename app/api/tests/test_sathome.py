"""The Satellite home page: ways in, picture ages and the "so what" for each find."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from worldmodel_api import sathome, worthwatch

NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    worthwatch.forget()
    return tmp_path


ITEMS = [
    {"layer_id": "ports", "item_id": "port1188", "name": "Bonny", "category": None, "size": 900.0, "entity_id": "NGA", "lat": 4.43, "lon": 7.15},
    {"layer_id": "refineries", "item_id": "r1", "name": "Port Harcourt refinery", "category": None, "size": None, "entity_id": "NGA", "lat": 4.75, "lon": 7.05},
    {"layer_id": "power_plants", "item_id": "p1", "name": "Afam", "category": "Gas", "size": 900.0, "entity_id": "NGA", "lat": 4.9, "lon": 7.3},
]


def fake_q(sql, params=None):
    if "information_schema" in sql:
        return [{"x": 1}]
    layers, s, n, w, e = params
    return [dict(r) for r in ITEMS if r["layer_id"] in layers and s <= r["lat"] <= n and w <= r["lon"] <= e]


def finds():
    return [
        {"id": "region:canterbury:browner:2026-12", "watch": "region", "group": "Fields", "title": "Canterbury: fields browner than usual",
         "confidence": "high", "why": "x", "check": "agrees", "lon": 172.0, "lat": -43.7, "size": 0.1, "place": 2, "open": "/spotting?tab=regions",
         "open_label": "Region line", "region": "canterbury", "country": "NZL", "when": None, "when_kind": "recent", "days": 30},
        {"id": "slick:s1", "watch": "slick", "group": "Sea", "title": "Possible oil slick, 14 km long", "confidence": "medium", "why": "y",
         "check": None, "lon": 7.2, "lat": 4.4, "size": 20, "place": 0, "open": "/?at=7.2,4.4,8&show=oil_slicks", "open_label": "Radar picture",
         "sea": True, "when": "2026-12-03T10:00:00", "when_kind": "picture", "mark_kind": "slick", "mark_id": "s1"},
        {"id": "event:gdacs:1", "watch": "event", "group": "Event", "title": "Flood: Rivers State", "confidence": "high", "why": "z",
         "check": None, "lon": 7.1, "lat": 4.6, "size": 1, "place": 0, "open": "/spotting?tab=events&event=1", "open_label": "Pictures",
         "country": "NGA", "when": "2026-12-06", "when_kind": "alert"},
        {"id": "land:b1", "watch": "bare", "group": "Land", "title": "New bare ground: 18 ha", "confidence": "low", "why": "w",
         "check": None, "lon": 172.4, "lat": -43.6, "size": 18, "place": 2, "open": "/spotting?tab=land", "open_label": "Then and now",
         "when": "2025", "when_kind": "yearly map"},
    ]


def test_age_words():
    assert sathome.age({"when_kind": "yearly map", "when": "2025"}, NOW) == "From the 2025 yearly map"
    assert sathome.age({"when_kind": "picture", "when": "2026-12-03T12:00:00Z"}, NOW) == "Picture 5 days old"
    assert sathome.age({"when_kind": "reports", "when": "2026-12-08T06:00:00+00:00"}, NOW) == "Last heard 6 hours ago"
    assert sathome.age({"when_kind": "alert", "when": "2026-12-08"}, NOW) == "Alert 12 hours old"
    assert sathome.age({"when_kind": "recent", "days": 30}, NOW) == "Pictures from the last 30 days"
    assert sathome.age({"when_kind": "picture", "when": None}, NOW) is None


def test_so_what_sea_and_event():
    sl = finds()[1]
    got = sathome.so_what(sl, sathome.near(fake_q, sl["lon"], sl["lat"], 40))
    assert "Bonny" in got["text"] and got["sectors"][0] == "oil"
    assert any(x["href"] == "/transport?tab=pressure&place=port:port1188" for x in got["links"])
    assert any(x["href"] == "/sectors/oil?country=NGA" for x in got["links"])
    ev = finds()[2]
    got = sathome.so_what(ev, sathome.near(fake_q, ev["lon"], ev["lat"], 50))
    assert got["text"].startswith("Within 50 km: 1 port, 1 refinery, 1 power plant (900 MW)")
    assert set(got["sectors"]) == {"oil", "gas"}


def test_so_what_region():
    got = sathome.so_what(finds()[0], [])
    assert got["sectors"] == ["dairy", "wheat", "sheep"]
    assert got["links"][0]["href"] == "/sectors/dairy?country=NZL"


def test_home_doors(home, monkeypatch):
    monkeypatch.setattr(worthwatch, "pool", lambda today=None, now=None: finds())
    near = sathome.home(fake_q, "near", now=NOW)
    ids = [f["id"] for f in near["finds"]]
    assert "region:canterbury:browner:2026-12" in ids and "slick:s1" not in ids
    assert "land:b1" not in ids  # low confidence: held back by the quiet rules
    assert near["notes"] and near["doors"] == {"near": 1, "news": 2, "commodity": 3}
    news = sathome.home(fake_q, "news", "spills", now=NOW)
    assert [f["id"] for f in news["finds"]] == ["slick:s1"]
    assert news["finds"][0]["age"] == "Picture 5 days old"
    com = sathome.home(fake_q, "commodity", now=NOW)
    assert com["pick"] == "commodity:wheat" and com["commodity"]["href"] == "/sectors/wheat"
    oil = sathome.home(fake_q, "commodity", "commodity:oil", now=NOW)
    assert {f["id"] for f in oil["finds"]} == {"slick:s1", "event:gdacs:1"}


def test_home_own_places(home, monkeypatch):
    import json

    from worldmodel_contract import local

    local.user_dir().mkdir(parents=True, exist_ok=True)
    (local.user_dir() / "settings.json").write_text(json.dumps({"sat_places": {"Niger delta": [6.5, 4.0, 7.5, 5.0], "bad": [5, 5, 4, 4]}}))
    assert local.load_settings()["sat_places"] == {"Niger delta": [6.5, 4.0, 7.5, 5.0]}
    monkeypatch.setattr(worthwatch, "pool", lambda today=None, now=None: finds())
    got = sathome.home(fake_q, "near", "place:Niger delta", now=NOW)
    assert {f["id"] for f in got["finds"]} == {"slick:s1", "event:gdacs:1"}
    assert any(c["id"] == "place:Niger delta" and c["count"] == 2 for c in got["chips"])
