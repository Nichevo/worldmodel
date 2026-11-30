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
