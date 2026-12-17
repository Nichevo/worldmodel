"""Rulers matched to border names by whole words, looked up rather than tried one by one."""

from worldmodel_api import longhistory


def _row(person, over, start, end, links=1):
    return {"person": person, "name": person, "post": "king", "over_qid": "", "over_name": over,
            "from_year": start, "to_year": end, "links": links, "url": ""}


def test_ruler_names_match_whole_words_only():
    idx = {"by_qid": {"Q1": []}, "aliases": {}, "by_name": {
        "sweden": [_row("Gustav", "Sweden", 1520, 1560)],
        "ming": [_row("Hongzhi", "Ming", 1487, 1505)],  # under four letters is too short to match inside names
        "great ming": [_row("Zhengde", "Great Ming", 1505, 1521)],
        "swede": [_row("Nobody", "Swede", 1500, 1600)],
    }}
    got = [r["name"] for r in longhistory.rulers_of(idx, 1530, ["Kingdom of Sweden"], [])]
    assert got == ["Gustav"]
    assert [r["name"] for r in longhistory.rulers_of(idx, 1510, ["Great Ming Dynasty"], [])] == ["Zhengde"]
    assert longhistory.rulers_of(idx, 1510, ["Swedenborg"], []) == []
    # Asked again for another year: the same matches, from the kept list.
    assert [r["name"] for r in longhistory.rulers_of(idx, 1550, ["Kingdom of Sweden"], [])] == ["Gustav"]
    assert len(idx["_cands"]) == 3
