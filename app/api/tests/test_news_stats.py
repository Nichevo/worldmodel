"""news_stats: kinds of news, day series, before-window count and rank for the map news panel's numbers card."""

from worldmodel_api import news_stats as ns


def _i(key, day, head, ents, source="feeds", topic="", outlet="BBC World", tone="neutral"):
    return {"key": key, "source": source, "date": day, "headline": head, "detail": "", "topic": topic,
            "entities": ents, "outlet": outlet, "tone": tone}


def test_kind_of_uses_wikipedia_section_then_words():
    assert ns.kind_of(_i("w1", "2026-12-20", "Border guards deployed", ["BGD"], "wikipedia",
                         "Armed conflicts and attacks")) == "conflict"
    assert ns.kind_of(_i("w2", "2026-12-20", "Police fire tear gas at protesters in Dhaka", ["BGD"], "wikipedia",
                         "Law and crime")) == "unrest"
    assert ns.kind_of(_i("f1", "2026-12-20", "Coal mine explosion kills 42", ["IND"])) == "disaster"
    assert ns.kind_of(_i("f2", "2026-12-20", "A little boy's thank you letter takes this Indian film to Oscars", ["IND"])) == "culture"
    assert ns.kind_of(_i("f3", "2026-12-20", "Central bank holds interest rates", ["IND"])) == "economy"
    assert ns.kind_of(_i("f4", "2026-12-20", "Something quite ordinary happened", ["IND"])) == "other"
    assert ns.kind_of(_i("f5", "2026-12-20", "All Blacks coach names squad after Test match win over England", ["NZL"])) == "culture"


def test_stats_counts_world_mix_series_and_rank():
    items = [
        _i("a", "2026-12-10", "Flood kills 9", ["IND"]),
        _i("b", "2026-12-18", "Airstrikes hit border town", ["IND", "PAK"], outlet="Reuters", tone="bad"),
        _i("c", "2026-12-20", "Election date set", ["IND"]),
        _i("d", "2026-12-20", "Election date set", ["GBR"]),
        _i("e", "2026-12-19", "Missile attack", ["UKR"]),
        _i("f", "2026-12-19", "Missile attack again", ["UKR"]),
        _i("g", "2026-12-19", "Missile attack three", ["UKR"]),
        _i("x", "2026-12-18", "GDELT count", ["IND"], source="gdelt"),
    ]
    s = ns.stats("IND", "2026-12-17", "2026-12-20", items)
    assert s["total"] == 2 and s["world_total"] == 6
    assert s["mine"]["conflict"] == 1 and s["mine"]["politics"] == 1 and s["world"]["conflict"] == 4
    assert s["before"] == 0  # 13th-16th: nothing (the flood on the 10th is earlier still)
    assert [p["n"] for p in s["series"]] == [1, 0, 1] and s["step"] == "day"  # 18th-20th, the days news was kept
    assert s["series"][0]["trouble"] == 1
    assert s["rank"] == 2 and s["with"] == [{"entity": "PAK", "n": 1}]
    assert s["tone"]["bad"] == 1 and s["n_outlets"] == 2
    s2 = ns.stats("IND", "2026-12-01", "2026-12-05", items)
    assert s2["before"] is None and s2["total"] == 0 and s2["rank"] is None
