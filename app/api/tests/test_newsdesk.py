"""The Newsdesk link reads Newsdesk's summary package (from its address, else its file) and writes worldmodel's groups."""

import json

import httpx

from worldmodel_api import newsdesk

PKG = {
    "format": 1, "made_at": "2026-12-20T10:00:00+00:00", "api": "http://127.0.0.1:8020",
    "top_stories": [2, 1, 99],
    "stories": {
        "1": {"id": 1, "title": "Talks in Geneva", "outlets": 5, "languages": 3, "score": 61.5, "countries": ["UKR", "RUS"],
              "entities": ["group:EUU"], "market_moving": False, "link": "http://127.0.0.1:8020/story/1"},
        "2": {"id": 2, "title": "Rates held", "outlets": 9, "languages": 4, "score": 70.0, "countries": ["NZL"],
              "market_moving": True, "link": "http://127.0.0.1:8020/story/2", "new_field": "ignored"},
    },
    "countries": {"NZL": [2], "UKR": [1]},
    "entities": {"group:EUU": [1]},
}


def _fresh(monkeypatch):
    monkeypatch.setattr(newsdesk, "_cache", {"at": 0.0, "key": None, "pkg": None, "from": None, "error": None})


def _folder(tmp_path, pkg=PKG):
    out = tmp_path / "Newsdesk" / "var" / "out"
    out.mkdir(parents=True)
    (out / "summary.json").write_text(json.dumps(pkg), encoding="utf-8")
    return tmp_path / "Newsdesk"


def _no_answer(*a, **k):
    raise httpx.ConnectError("refused")


def test_reads_file_when_newsdesk_does_not_answer(tmp_path, monkeypatch):
    _fresh(monkeypatch)
    monkeypatch.setattr(newsdesk.httpx, "get", _no_answer)
    s = {"newsdesk_url": "http://127.0.0.1:8020", "newsdesk_folder": str(_folder(tmp_path))}
    got = newsdesk.top(s)
    assert got["ok"] and [x["id"] for x in got["stories"]] == [2, 1]  # unknown id 99 skipped
    assert got["stories"][0]["market_moving"] is True and "new_field" not in got["stories"][0]
    assert newsdesk.summary(s)["from"] == "file"


def test_links_follow_the_address_set_here(tmp_path, monkeypatch):
    _fresh(monkeypatch)

    class R:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return PKG

    monkeypatch.setattr(newsdesk.httpx, "get", lambda *a, **k: R())
    s = {"newsdesk_url": "http://192.168.1.5:8020", "newsdesk_folder": str(tmp_path / "none")}
    got = newsdesk.about(s, "NZL")
    assert got["stories"][0]["link"] == "http://192.168.1.5:8020/story/2" and got["home"] == "http://192.168.1.5:8020"
    assert [x["id"] for x in newsdesk.about(s, "EUU")["stories"]] == [1]  # groups through Newsdesk's entity tags
    assert newsdesk.about(s, "FJI")["stories"] == []


def test_missing_or_unknown_format_says_why(tmp_path, monkeypatch):
    _fresh(monkeypatch)
    monkeypatch.setattr(newsdesk.httpx, "get", _no_answer)
    got = newsdesk.top({"newsdesk_url": "http://127.0.0.1:8020", "newsdesk_folder": str(tmp_path / "none")})
    assert not got["ok"] and "not running" in got["error"]
    _fresh(monkeypatch)
    base = _folder(tmp_path, {**PKG, "format": 7})
    got = newsdesk.top({"newsdesk_url": "", "newsdesk_folder": str(base)})
    assert not got["ok"] and got["stories"] == []


def test_default_folder_is_beside_worldmodel(tmp_path):
    root = tmp_path / "worldmodel" / "var"
    root.mkdir(parents=True)
    assert newsdesk.folder({}, root) == (tmp_path / "Newsdesk").resolve()


def test_names_written_only_when_changed(tmp_path):
    base = tmp_path / "Newsdesk"
    s = {"newsdesk_folder": str(base)}
    groups = [("EUU", "European Union", "EU", "European Union|EU27"), ("NATO", "North Atlantic Treaty Organization", "NATO", "")]
    assert newsdesk.write_names(s, groups) == "no Newsdesk folder"
    (base / "var").mkdir(parents=True)
    assert newsdesk.write_names(s, groups) == "written"
    got = json.loads((base / "var" / "in" / "names.json").read_text(encoding="utf-8"))
    eu = got["entities"][0]
    assert eu["id"] == "group:EUU" and eu["kind"] == "group" and eu["names"]["*"] == ["EU", "EU27"]
    assert newsdesk.write_names(s, groups) == "unchanged"
