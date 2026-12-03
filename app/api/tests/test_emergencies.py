"""Plane emergencies: squawk codes tagged, each plane and code written once in three hours."""

from worldmodel_api import emergencies as em


def plane(pid, squawk=None, emergency=None, lon=174.0, lat=-37.0):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"id": pid, "callsign": "ANZ1", "squawk": squawk, "emergency": emergency}}


def test_tag():
    p = {"squawk": "7700"}
    assert em.tag(p) and p["emergency"] == "General emergency"
    p = {"squawk": "1200", "emergency": "none"}
    assert not em.tag(p) and "emergency" not in p
    p = {"squawk": None, "emergency": "minfuel"}
    assert em.tag(p) and p["emergency"] == "Minfuel"


def test_log_once(tmp_path):
    log = em.Log(folder=tmp_path)
    feats = [plane("abc", "7700"), plane("def", "7600")]
    for f in feats:
        em.tag(f["properties"])
    assert log.note(feats, "OpenSky", now=1_000_000) == 2
    assert log.note(feats, "OpenSky", now=1_000_060) == 0
    assert log.note(feats[:1], "OpenSky", now=1_000_060 + em.SAME - 10) == 0  # still squawking: the same emergency
    assert log.note(feats[:1], "OpenSky", now=1_000_060 + 3 * em.SAME) == 1  # heard again hours later: a new one
    rows = [r for r in em.Log(folder=tmp_path).recent(10_000_000)]
    assert {r["code"] for r in rows} == {"7700", "7600"} and rows[0]["lon"] == 174.0


def test_cleared_and_heard_again(tmp_path):
    log = em.Log(folder=tmp_path)
    f = plane("abc", "7700")
    em.tag(f["properties"])
    assert log.note([f], "OpenSky", now=1_000_000) == 1
    log.note([f], "OpenSky", now=1_000_000 + em.MORE_EVERY)  # heard again ten minutes on
    ok = plane("abc", "1234")
    em.tag(ok["properties"])
    log.note([ok], "OpenSky", now=1_000_000 + em.MORE_EVERY + 300)
    row = em.Log(folder=tmp_path).recent(10_000_000)[0]
    assert row["hits"] == 2 and row["cleared"] == 1_000_000 + em.MORE_EVERY + 300
    assert em.check_state(row)["state"] == "repeated"


def test_second_opinion(tmp_path):
    log = em.Log(folder=tmp_path)
    f = plane("abc", "7500")
    em.tag(f["properties"])
    log.note([f], "OpenSky", now=1_000_000)
    assert list(log.to_check)[0][:3] == ("abc", "7500", 1_000_000)
    log.add_check("abc", "7500", 1_000_000, "adsb.lol", 1_000_020, "3437", False, True)
    row = em.Log(folder=tmp_path).recent(10_000_000)[0]
    st = em.check_state(row)
    assert st["state"] == "contradicted" and "3437" in st["note"] and "same time" in st["note"]
    # adsb.lol's own list then has it too: confirmed
    log.note([f], "adsb.lol", now=1_000_060)
    row = em.Log(folder=tmp_path).recent(10_000_000)[0]
    assert em.check_state(row)["state"] == "confirmed" and row["sources"] == ["OpenSky", "adsb.lol"]


def test_poll_codes(tmp_path, monkeypatch):
    class Client:
        def get(self, url):
            class R:
                def raise_for_status(self):
                    pass

                def json(self):
                    if url.endswith("7700"):
                        return {"ac": [{"hex": "c822af", "flight": "ANZ5 ", "squawk": "7700", "lat": -37.0, "lon": 174.8, "alt_baro": 9000, "t": "B789"}]}
                    return {"ac": []}
            return R()

    log = em.Log(folder=tmp_path)
    ck = em.Checker(log)
    monkeypatch.setattr(em.time, "sleep", lambda s: None)
    assert ck.poll_codes(Client(), 1_000_000) == 1
    row = log.recent(10_000_000)[0]
    assert row["source"] == "adsb.lol" and row["type"] == "B789" and row["airline"] == "Air New Zealand"
    assert em.check_state(row)["state"] == "confirmed"
