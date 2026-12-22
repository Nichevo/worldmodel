"""The big shocks list (shocks.yaml) is complete and consistent."""

import re

from worldmodel_contract import catalogue

MONTH = re.compile(r"^\d{4}-\d{2}$")


def test_shocks_are_well_formed():
    cat = catalogue.shocks()
    areas = cat["areas"]
    ents = catalogue.entities()
    episodes = {e["id"] for e in catalogue.episodes()["episodes"]}
    assert len(areas) >= 12
    assert len({a["id"] for a in areas}) == len(areas)
    for a in areas:
        assert a["group"] in cat["groups"], a["id"]
        assert a["measure"] in ("index", "points"), a["id"]
        assert a["money"] in ("usd", "own", "none"), a["id"]
        assert a.get("chain") in (None, "pct"), a["id"]
        assert a["choices"] and all(c["indicator"] and c["label"] for c in a["choices"]), a["id"]
        assert all(e in ents for e in a["entities"]), a["id"]
        assert len(a["window"]) == 2 and all(0 < w <= 120 for w in a["window"]), a["id"]
        assert len(a["shocks"]) >= 5, a["id"]
        starts = [s["start"] for s in a["shocks"]]
        assert starts == sorted(starts), f"{a['id']}: shocks in date order"
        for s in a["shocks"]:
            assert MONTH.match(s["start"]), (a["id"], s["start"])
            assert s["title"] and s["note"] and len(s["note"]) < 200, (a["id"], s["title"])
            assert s["url"].startswith("https://en.wikipedia.org/"), (a["id"], s["title"])
            assert not s.get("episode") or s["episode"] in episodes, (a["id"], s["episode"])
            assert all(e in a["entities"] for e in s["only"]), (a["id"], s["title"])
