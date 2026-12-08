"""Earth orbit tab: numbers from a small satellite catalogue, the SOCRATES close approach summary,
the daily line kept for the "usual week", and the four signals. Network replaced."""

from datetime import date

from worldmodel_api import orbit

SATCAT = """OBJECT_NAME,OBJECT_ID,NORAD_CAT_ID,OBJECT_TYPE,OPS_STATUS_CODE,OWNER,LAUNCH_DATE,LAUNCH_SITE,DECAY_DATE,PERIOD,INCLINATION,APOGEE,PERIGEE,RCS,DATA_STATUS_CODE,ORBIT_CENTER,ORBIT_TYPE
FENGYUN 1C,1999-025A,25730,PAY,-,PRC,1999-05-10,TSC,,101,98.6,860,840,,,EA,ORB
FENGYUN 1C DEB,1999-025B,29000,DEB,,PRC,1999-05-10,TSC,,101,98.6,870,830,,,EA,ORB
FENGYUN 1C DEB,1999-025C,29001,DEB,,PRC,1999-05-10,TSC,,101,98.6,880,820,,,EA,ORB
FENGYUN 1C DEB,1999-025D,29002,DEB,,PRC,1999-05-10,TSC,2015-03-01,101,98.6,500,400,,,EA,IMP
STARLINK-1,2020-001A,45000,PAY,+,US,2020-01-07,AFETR,,95,53,470,460,,,EA,ORB
STARLINK-2,2020-001B,45001,PAY,+,US,2020-01-07,AFETR,,95,53,470,460,,,EA,ORB
SL-16 R/B,1990-010B,20000,R/B,,CIS,1990-02-01,TYMSC,,100,71,840,820,,,EA,ORB
GPS 1,2000-020A,26000,PAY,+,US,2000-05-01,AFETR,,718,55,20200,20100,,,EA,ORB
LUNAR THING,2019-001A,44000,PAY,+,PRC,2019-01-01,XSC,,,,,,,,MO,ORB
"""
INFO = {"zone": {"low": 650, "high": 1000},
        "breakups": [{"launch": "1999-025", "year": 2007, "what": "Fengyun-1C", "cause": "Chinese anti-satellite test", "kind": "weapon"}],
        "esa_index": [{"year": 2025, "value": 4, "about": True}, {"year": 2026, "value": 50, "about": True}]}

CSV = """NORAD_CAT_ID_1,OBJECT_NAME_1,DSE_1,NORAD_CAT_ID_2,OBJECT_NAME_2,DSE_2,TCA,TCA_RANGE,TCA_RELATIVE_SPEED,MAX_PROB,DILUTION
62902,COSMOS 2581 [+],2.280,62903,COSMOS 2582 [+],2.414,2026-12-09 03:56:14.411,0.005,0.000,1.231E-01,0.001
45000,STARLINK-1 [+],1.0,29000,FENGYUN 1C DEB [-],1.1,2026-12-10 01:00:00.000,0.050,14.2,2.0E-03,0.01
45001,STARLINK-2 [+],1.0,20000,SL-16 R/B [-],1.1,2026-12-11 01:00:00.000,0.800,10.1,3.0E-05,0.2
26000,GPS 1 [+],1.0,26001,GPS 2 [+],1.1,2026-12-12 01:00:00.000,4.900,0.5,1.0E-07,1.5
""".splitlines()


def test_catalogue_numbers():
    d = orbit.catalogue_numbers(SATCAT, date(2026, 12, 8), INFO)
    assert d["in_orbit"] == {"satellites": 4, "working": 3, "dead": 1, "rocket_bodies": 1, "debris": 2, "total": 7}
    assert d["higher"] == {"middle": 1}  # GPS; the Moon orbiter is left out
    shelf = {r[0]: r[1:] for r in d["shelf"]}
    assert shelf[450] == [2, 0, 0, 0] and shelf[850] == [0, 1, 0, 2] and shelf[800] == [0, 0, 1, 0]
    assert d["zone"] == {"low": 650, "high": 1000, "working": 0, "junk": 4, "ratio": None}
    b = d["breakups"][0]
    assert (b["launch"], b["what"], b["pieces"], b["still_up"], b["year"]) == ("1999-025", "Fengyun-1C", 3, 2, 2007)
    hist = {r[0]: r[1:] for r in d["history"]}
    assert hist[1999] == [1, 1, 3] and hist[2015] == [2, 1, 2] and hist[2026] == [4, 1, 2]
    ins = {r[0]: r[1:] for r in d["ins_outs"]}
    assert ins[2015] == [0, 1] and ins[2020] == [2, 0]


def test_approach_rows_and_days(tmp_path):
    got = orbit.approach_rows(CSV)
    assert got["total"] == 3 and got["formation"] == 1  # the Cosmos pair flies together
    assert got["within_1km"] == 2 and got["within_100m"] == 1 and got["with_debris"] == 2
    assert got["by_prob"][0][2] == "STARLINK-1 [+]" and [r[5] for r in got["by_range"]] == [0.05, 0.8, 4.9]
    a = orbit.Approaches(folder=tmp_path, fetch_lines=lambda url: iter(CSV))
    a.run()
    assert a.job["state"] == "done" and a.saved()["total"] == 3 and len(a.days()) == 1
    a.run()  # the same day again replaces its line
    assert len(a.days()) == 1
    s = a.summary(on=False)
    assert s["have"]["total"] == 3 and s["usual"] is None and s["job"]["state"] == "done"


def test_approaches_failure_keeps_old(tmp_path):
    a = orbit.Approaches(folder=tmp_path, fetch_lines=lambda url: iter(CSV))
    a.run()
    a.fetch_lines = lambda url: iter(["nothing,here"])
    a.run()
    assert a.job["state"] == "failed" and "empty" in a.job["error"] and a.saved()["total"] == 3


def test_signals():
    cat = orbit.catalogue_numbers(SATCAT, date(2026, 12, 8), INFO)
    cat["zone"].update(working=658, junk=7825, ratio=11.9)
    cat["breakups"].append({"launch": "2024-140", "what": "Long March 6A upper stage", "year": 2024, "cause": "x", "kind": "stage", "pieces": 705, "still_up": 572})
    app = {"on": True, "have": {"total": 200000, "within_1km": 9000}, "usual": 150000}
    s = {x["id"]: x for x in orbit.signals(cat, app, INFO, date(2026, 12, 8))}
    assert s["zone"]["value"] == "12 to 1" and s["zone"]["level"] == "bad"
    assert s["breakup"]["value"] == "572 pieces" and s["breakup"]["level"] == "warn"
    assert s["approaches"]["level"] == "bad" and "150,000" in s["approaches"]["say"]
    assert s["esa"]["value"] == "about 50" and "about 4" in s["esa"]["say"]
    off = {x["id"]: x for x in orbit.signals(None, {"on": False}, INFO, date(2026, 12, 8))}
    assert off["zone"]["level"] == "none" and off["approaches"]["value"] == "switched off"


def test_typed_list_loads():
    info = orbit.typed()
    assert info["zone"]["low"] < info["zone"]["high"]
    assert all({"launch", "year", "what", "cause", "kind"} <= set(b) for b in info["breakups"])
    assert info["esa_index"][-1]["value"] > 1
