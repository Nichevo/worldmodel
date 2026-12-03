"""What became of plane emergencies: positions, routes, OpenSky records and Aviation Herald headlines."""

from worldmodel_api import emergency_outcomes as eo

AKL = {"name": "Auckland Airport", "iata": "AKL", "icao": "NZAA", "city": "Auckland", "lon": 174.79, "lat": -37.008}
WLG = {"name": "Wellington Airport", "iata": "WLG", "icao": "NZWN", "city": "Wellington", "lon": 174.805, "lat": -41.327}
CHC = {"name": "Christchurch Airport", "iata": "CHC", "icao": "NZCH", "city": "Christchurch", "lon": 172.532, "lat": -43.489}
INDEX = {k: a for a in (AKL, WLG, CHC) for k in (a["iata"], a["icao"])}
ROUTE = {"codes": "NZAA-NZCH", "airports": [AKL, CHC]}
T0 = 1_800_000_000


def emergency(**kw):
    return {"at": T0, "id": "c822af", "code": "7700", "what": "General emergency", "callsign": "ANZ531", "airline": "Air New Zealand",
            "type": "A320", "reg": "ZK-OXA", "lon": 174.9, "lat": -39.0, "source": "OpenSky", **kw}


def path(*pts):
    return [(T0 + m * 60, lon, lat, alt) for m, lon, lat, alt in pts]


def test_positions_diverted_returned_planned():
    ap = eo.Airports(INDEX)
    now = T0 + 6 * 3600
    to_wlg = path((-20, 174.79, -37.1, 800), (0, 174.9, -39.0, 10000), (40, 174.82, -41.25, 900))
    out = eo.with_route(eo.from_positions(emergency(), to_wlg, ap, now), ROUTE)
    assert out["kind"] == "diverted" and "Wellington" in out["label"] and out["basis"] == "estimated" and out["planned"]["to"] == "Christchurch (CHC)"
    back = path((-20, 174.79, -37.1, 800), (0, 174.9, -38.0, 10000), (30, 174.8, -37.05, 600))
    assert eo.with_route(eo.from_positions(emergency(), back, ap, now), ROUTE)["kind"] == "returned"
    on = path((-20, 174.79, -37.1, 800), (0, 174.9, -39.0, 10000), (60, 172.55, -43.45, 700))
    assert eo.with_route(eo.from_positions(emergency(), on, ap, now), ROUTE)["kind"] == "planned"
    # no route known: just where it came down, and a return when it came back to where it took off
    assert eo.from_positions(emergency(), back, ap, now)["kind"] == "returned"
    assert eo.from_positions(emergency(), to_wlg, ap, now)["label"] == "Landed at Wellington (WLG)"


def test_positions_flying_lost_none():
    ap = eo.Airports(INDEX)
    pts = path((0, 174.9, -39.0, 10000), (20, 175.0, -40.0, 10000))
    assert eo.from_positions(emergency(), pts, ap, T0 + 25 * 60)["kind"] == "flying"
    assert eo.from_positions(emergency(), pts, ap, T0 + 6 * 3600)["kind"] == "lost"
    assert eo.from_positions(emergency(), [], ap, T0 + 6 * 3600)["kind"] == "unknown"
    # an earlier flight that day is not this one
    two = path((-300, 174.79, -37.0, 500), (-280, 174.8, -41.3, 600)) + pts
    assert eo.flight_around(two, T0)[0][0] == T0


def test_record():
    ap = eo.Airports(INDEX)
    rec = eo.pick_record([{"firstSeen": T0 - 9000, "lastSeen": T0 - 5000, "estArrivalAirport": "NZCH"},
                          {"firstSeen": T0 - 1200, "lastSeen": T0 + 2400, "estDepartureAirport": "NZAA", "estArrivalAirport": "NZWN"}], T0)
    assert rec["to"] == "NZWN"
    out = eo.with_route({**eo.from_record(rec, ap), "sure": True}, ROUTE)
    assert out["kind"] == "diverted" and out["basis"] == "record"


PAGE = """<span class="bheadline_avherald">Wednesday Dec  2nd 2026</span>
<td><img class="frame" src="/images/incident.gif" alt="Incident" title="Incident"></td><td align="left"><a href="/h?article=5491aaaa&amp;opt=0"><span class="headline_avherald">Air New Zealand A320 near Wellington on Dec 1st 2026, engine shut down in flight</span></a></td>
<td><img class="frame" src="/images/incident.gif" alt="Incident" title="Incident"></td><td align="left"><a href="/h?article=5491bbbb&amp;opt=0"><span class="headline_avherald">Skywest CRJ2 enroute on Nov 28th 2026, decompression</span></a></td>
<td><img class="frame" src="/images/news.gif" alt="News" title="News"></td><td>The lawsuit <a href="https://avherald.com/h?article=53c8958a">Explanation</a></td>"""


def test_avherald():
    heads = eo.parse_avherald(PAGE)
    assert [h["id"] for h in heads] == ["5491aaaa", "5491bbbb"]
    assert heads[0]["who"] == "Air New Zealand" and heads[0]["type"] == "A320" and heads[0]["place"] == "Wellington" and heads[0]["day"] == "2026-12-01"
    assert heads[1]["place"] is None and heads[1]["who"] == "Skywest"
    at = 1_796_169_600 + 3600  # 2026-12-01 01:00 UTC
    hit = eo.match_report(emergency(at=at), heads, "ANZ", "A320")
    assert hit and hit["match"] == "likely" and hit["url"].endswith("5491aaaa")
    assert eo.match_report(emergency(at=at), heads, "ANZ", "B789") is None  # another plane type
    assert eo.match_report(emergency(at=at + 5 * 86400), heads, "ANZ", "A320") is None  # days away
    assert eo.match_report(emergency(at=at, type=None), heads, "ANZ", None)["match"] == "possible"


def test_build(tmp_path, monkeypatch):
    monkeypatch.setattr(eo, "_kept_file", lambda: tmp_path / "kept.json")
    monkeypatch.setattr(eo, "_kept", {"data": None})
    monkeypatch.setattr(eo, "REPORTS", eo.Reports(tmp_path))
    monkeypatch.setattr(eo, "over", lambda lon, lat: {"iso3": "NZL", "name": "New Zealand"})

    class Store:
        def tracks_many(self, ids, a, b):
            return {"c822af": path((-20, 174.79, -37.1, 800), (0, 174.9, -39.0, 10000), (40, 174.82, -41.25, 900))}

        def lookup(self, kind, key, age):
            return (ROUTE, T0) if kind == "route" and key == "ANZ531" else None

    row = emergency(checks=[{"by": "adsb.lol", "agrees": True, "heard": True, "squawk": "7700", "when": T0}], sources=["OpenSky", "adsb.lol"])
    got = eo.build([row], Store(), INDEX, now=T0 + 3 * 86400)[0]
    assert got["check"]["state"] == "confirmed" and got["outcome"]["kind"] == "diverted" and got["over"]["name"] == "New Zealand"
    assert any("TAIC" in x["label"] for x in got["links"])
    assert (tmp_path / "kept.json").exists()  # old enough to keep
    # a false reading gets no route look-up and says so
    bad = emergency(id="aaaaaa", checks=[{"by": "adsb.lol", "agrees": False, "heard": True, "squawk": "3437", "when": T0}])
    got = eo.build([bad], Store(), INDEX, now=T0 + 3 * 86400)[0]
    assert got["check"]["state"] == "contradicted" and "likely not a real emergency" in got["outcome"]["label"]
