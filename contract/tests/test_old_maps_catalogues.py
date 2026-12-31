"""War campaigns, old trade routes and the peoples list (campaigns, trade_routes and peoples.yaml)."""

import json

from worldmodel_contract import catalogue


def _inside(box, lon, lat, slack=0.15):
    w, s, e, n = box
    dx, dy = (e - w) * slack, (n - s) * slack
    return w - dx <= lon <= e + dx and s - dy <= lat <= n + dy


def test_campaigns():
    wars = catalogue.campaigns()
    assert len(wars) == 12
    for w in wars:
        assert w["wiki"] and w["end"] and w["from"] <= w["to"], w["id"]
        assert w["ground"] or w["split"] or (w["a"]["states"] and w["b"]["states"]), f"{w['id']}: nothing to colour"
        years = [s["year"] for s in w["steps"]]
        assert years == sorted(years) and w["from"] <= years[0] and years[-1] <= w["to"], w["id"]
        if w["split"] or w["ground"]:
            assert w["north"] in ("a", "b") and all(s["front"] for s in w["steps"]), w["id"]
        for s in w["steps"]:
            where = f"{w['id']}: {s['title']}"
            assert s["when"] and s["text"] and s["wiki"], where
            for b in s["battles"]:
                assert _inside(w["box"], b["lon"], b["lat"]), f"{where}: {b['name']} is off the map"
            if s["front"]:
                assert [p[0] for p in s["front"]] == sorted(p[0] for p in s["front"]), f"{where}: the front runs west to east"
    json.dumps(wars)


def test_trade_routes():
    routes = catalogue.trade_routes()
    assert len(routes) == 13 and len({r["id"] for r in routes}) == 13
    for r in routes:
        assert r["links"] and r["goods"] and r["text"], r["id"]
        assert all(link["url"].startswith("https://") for link in r["links"]), r["id"]
        for path in r["paths"]:
            assert len(path) >= 2
            assert all(abs(b[0] - a[0]) < 180 for a, b in zip(path, path[1:])), f"{r['id']}: a line runs the wrong way round the world"
    assert next(r for r in routes if r["id"] == "slave_trade")["name"] == "Atlantic slave trade"
    json.dumps(routes)


def test_peoples():
    p = catalogue.peoples()
    assert p["until"] == 1900 and p["years"][0] == -3000 and 1492 not in p["years"]
    assert not any("Empire" in n for n in p["names"])
    assert set(p["rename"]) <= p["names"], "a rename for a name that is not read"
