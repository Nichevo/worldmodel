"""economy_now.yaml: the Economy now card and World grid figures."""

from worldmodel_contract import catalogue, sectors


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


def test_markets_and_currencies():
    card = catalogue.economy_now()
    assert {g["name"] for g in card["markets"]} >= {"10-year bond yields", "Currencies", "Share prices", "Commodities"}
    for g in card["markets"]:
        assert g.get("change") in ("pt", "pct") and g["rows"]
        assert all(r["label"] and r["entity"] and r["use"] for r in g["rows"])
    cur = card["currencies"]
    assert "NZD" in cur["bases"] and "USD" in cur["bases"] and set(cur["majors"]) >= {"USD", "EUR", "JPY"}
    assert set(cur["tie_to"]) <= set(sectors.prices())
    assert not {"logs", "sawnwood", "plywood"} & set(cur["tie_to"])  # quoted in other money and turned into dollars: they follow the currencies
    anz = card["own_index"]["NZL"]
    assert anz["index"] == "anz_all" and {p["price"] for p in anz["parts"]} >= {"anz_dairy", "anz_meat"}
    chapters = [c for p in anz["parts"] for c in p["chapters"]]
    assert len(chapters) == len(set(chapters)) and all(len(c) == 2 for c in chapters)
