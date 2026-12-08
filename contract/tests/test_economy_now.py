"""economy_now.yaml: the Economy now card and World grid figures."""

from worldmodel_contract import catalogue


def test_figures_are_well_formed():
    card = catalogue.economy_now()
    figs = [f for g in card["groups"] for f in g["figures"]]
    ids = [f["id"] for f in figs]
    assert len(ids) == len(set(ids)) and len(ids) >= 30
    assert all(f["use"] and f.get("change", "pt") in ("pt", "pct") for f in figs)
    assert sum(1 for f in figs if f.get("key")) >= 10 and sum(1 for f in figs if f.get("grid")) >= 6
    cal = {r.get("indicator") for r in catalogue.release_calendar()}
    assert all(f["calendar"] in cal for f in figs if f.get("calendar"))
    assert card["sets"] and all(s.get("ids") or s.get("group") or s.get("all") for s in card["sets"])
