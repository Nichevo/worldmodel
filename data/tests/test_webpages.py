"""Web sources: one list for scrape and verify, looking for a page that moved, and the save queue."""

import json
from datetime import date

import pytest
from typer.testing import CliRunner

from worldmodel_contract import webpages as wp
from worldmodel_data import cli, pagefind, savequeue, verify, webpages
from worldmodel_data.config import paths
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.scrape import PageReader, ScrapeStopped


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path / "var"))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    return tmp_path / "var"


class FakeConn:
    source_id = "un_vetoes"

    def __init__(self, pages):
        self.pages = pages
        self.asked = []

    def get(self, url, dest):
        self.asked.append(url)
        got = self.pages[url]
        if isinstance(got, Exception):
            raise got
        dest.write_text(got, encoding="utf-8")


# ----------------------------------------------------------------------------- one list of names
def test_scrape_and_verify_share_names():
    assert webpages.ALIASES["vetoes"] == "un_vetoes" and "un_vetoes" in webpages.SCRAPE_ORDER
    keys = {t.key for t in verify.targets()}
    assert webpages.verify_name("vetoes", keys) == "un_vetoes"
    assert webpages.verify_name("elections", keys) == "nz_election_turnout"
    assert webpages.verify_name("gfp_china", keys) == "gfp_china"
    assert "did you mean vetoes" in webpages.suggest("vetos", webpages.ALIASES)


def test_every_scraped_source_has_a_check_page():
    for s in webpages.SCRAPE_ORDER:
        if s == "my_tables":
            continue  # its first table's page, once you add one
        url, expect, what = webpages.check_page(s, date(2026, 12, 9))
        assert url.startswith("https://") and expect and what


def test_scrape_suggests_a_close_name(home):
    out = CliRunner().invoke(cli.app, ["scrape", "vetos"])
    assert out.exit_code == 2 and "did you mean vetoes" in out.output


def test_write_list_names_each_page_once(home):
    data = webpages.write_list(paths(), CONNECTORS)
    ids = [x["id"] for x in data["verify"]]
    assert len(ids) == len(set(ids))
    vetoes = next(x for x in data["verify"] if x["id"] == "un_vetoes:vetoes.html")
    assert not vetoes["due"]  # the site still works: nothing for you to save
    assert vetoes["saved_at"] is None and vetoes["how"] == "page"
    from worldmodel_contract import fetch_methods as fm
    fm.set_choice("un_vetoes", "verify", home)
    data = webpages.write_list(paths(), CONNECTORS)
    assert next(x for x in data["verify"] if x["id"] == "un_vetoes:vetoes.html")["due"]
    assert json.loads(wp.web_sources_path(home).read_text())["scrape"][0]["source"] == "world_prison_brief"


# ----------------------------------------------------------------------------- looking for a moved page
def test_finds_frames_scripts_links_and_newer_years():
    html = ('<iframe src="/frame/table.html"></iframe><script src="/js/jquery.min.js"></script>'
            '<script src="/library/cases_e.js"></script><a href="/votes/veto-list">Security Council veto list</a>'
            '<a href="/about">About us</a>')
    base = "https://example.org/pages/vetoes.html"
    assert pagefind.frames(html, base) == ["https://example.org/frame/table.html"]
    assert pagefind.scripts(html, base) == ["https://example.org/library/cases_e.js"]
    assert pagefind.links(html, base, {"veto", "list"})[0][0] == "https://example.org/votes/veto-list"
    assert pagefind.next_years("https://x.org/asf-2023-24-chapter-1.zip", date(2026, 1, 1)) == [
        "https://x.org/asf-2025-26-chapter-1.zip", "https://x.org/asf-2024-25-chapter-1.zip"]
    assert pagefind.next_years("https://x.org/a/2025/data.xlsx", date(2025, 6, 1)) == []


def test_a_changed_page_is_looked_for_and_the_find_recorded(home, tmp_path):
    outer = "https://un.example/veto"
    conn = FakeConn({outer: '<html><iframe src="https://api.example/veto_table"></iframe></html>',
                     "https://api.example/veto_table": "<table>" + "<tr><td>negative vote</td></tr>" * 30 + "</table>"})
    with pytest.raises(ScrapeStopped, match="found a likely new place"):
        with PageReader(conn, planned=1, gap=0, jitter=0) as r:
            r.read(outer, tmp_path / "v.html", expect=r"negative vote", what="vetoes list")
    f = wp.finds(home)["un_vetoes"]
    assert f["url"] == outer and f["found"][0]["kind"] == "frame" and f["found"][0]["usable"]
    assert f["found"][0]["hits"] == 30


def test_a_chosen_move_is_read_from_then_on_and_clears_the_find(home, tmp_path):
    conn = FakeConn({"https://new.example/t": "<p>negative vote</p>"})
    wp.write_json(wp.finds_path(home), {"un_vetoes": {"url": "https://old.example/t", "found": []}})
    wp.set_move("un_vetoes", "https://old.example/t", "https://new.example/t", "frame", home)
    with PageReader(conn, planned=1, gap=0) as r:
        assert "negative vote" in r.read("https://old.example/t", tmp_path / "t.html", expect="negative vote")
    assert conn.asked == ["https://new.example/t"]
    assert "un_vetoes" not in wp.finds(home)
    assert wp.undo_move("un_vetoes", root=home) and wp.moved("un_vetoes", "https://old.example/t", home) == "https://old.example/t"


def test_a_data_file_found_is_noted_but_not_offered_as_a_swap(home, tmp_path):
    page = "https://wto.example/disputes.htm"
    conn = FakeConn({page: '<div id="list"></div><script src="/library/dispute_case_arrays_e.js"></script>',
                     "https://wto.example/library/dispute_case_arrays_e.js": "ds_array[1] = {}; ds_array[2] = {};"})
    with pytest.raises(ScrapeStopped, match="needs a fix"):
        with PageReader(conn, planned=1, gap=0, jitter=0) as r:
            r.read(page, tmp_path / "d.html", expect=r"ds_array\[\d+\]", what="disputes list")
    found = wp.finds(home)["un_vetoes"]["found"][0]
    assert found["ok"] and not found["usable"] and "script file" in found["note"]


def test_a_check_does_not_overwrite_the_last_run(home, tmp_path):
    conn = FakeConn({"u": "<p>veto</p>"})
    with PageReader(conn, planned=1, gap=0, record=False) as r:
        r.read("u", tmp_path / "u.html", expect="veto")
    assert not (home / "warehouse" / "scrape_log.json").exists()


# ----------------------------------------------------------------------------- the save queue
def _targets():
    return [verify.Target("un_vetoes", "UN vetoes list", "https://un.example/veto", "vetoes.html", r"(?i)veto"),
            verify.Target("crisiswatch", "CrisisWatch november-2026", "https://cg.example/nov", "november-2026.html",
                          r"(?i)crisiswatch[\s\S]*november\W+2026", by_hand=True),
            verify.Target("nz_election_turnout", "Turnout by age", "https://el.example/", ".xlsx",
                          link=r"Turnout_by_Age[^\"']*\.xlsx", keep_name=True)]


def test_queue_takes_pages_in_any_order_and_turns_down_check_pages(home, tmp_path):
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    lines = []
    w = savequeue.Watch(paths(), _targets(), lines.append, places=[wp.drop_dir(home), downloads])
    wp.drop_dir(home).mkdir(parents=True)
    wp.mark_opened("crisiswatch:november-2026.html", home)
    (downloads / "CrisisWatch.html").write_text("<title>Just a moment...</title> verify you are human", encoding="utf-8")
    (downloads / "Turnout_by_Age_2023.xlsx").write_bytes(b"PK fake")
    w.scan()
    cw, vetoes, turnout = w.items[1], w.items[0], w.items[2]
    assert cw["status"] == "turned_down" and "check" in cw["note"]
    assert turnout["status"] == "arrived" and (home / "manual" / "nz_election_turnout" / "Turnout_by_Age_2023.xlsx").is_file()
    # dropped on the page: sorted by what is in it
    (wp.drop_dir(home) / "page.htm").write_text("<h1>CrisisWatch</h1> November 2026 " + "x" * 50000, encoding="utf-8")
    (downloads / "Vetoes - UN.html").write_text("<h1>Vetoes</h1><table></table>", encoding="utf-8")
    w.scan()
    assert cw["status"] == "arrived" and (home / "manual" / "crisiswatch" / "november-2026.html").is_file()
    assert vetoes["status"] == "arrived" and (home / "manual" / "un_vetoes" / "vetoes.html").is_file()
    assert not w.pending()
    got = w.run(hours=1, rounds=1, sleep=lambda s: None)
    assert len(got) == 3
    q = json.loads(wp.queue_path(home).read_text())
    assert q["running"] is False and {i["status"] for i in q["items"]} == {"arrived"}


def test_queue_stops_when_asked(home, tmp_path):
    w = savequeue.Watch(paths(), _targets()[:1], lambda s: None, places=[tmp_path])
    calls = []

    def sleep(s):
        calls.append(s)
        wp.queue_stop_path(home).write_text("stop")

    w.run(hours=1, sleep=sleep)
    assert len(calls) == 1 and not wp.queue_stop_path(home).exists()
    assert json.loads(wp.queue_path(home).read_text())["items"][0]["status"] == "waiting"


def test_files_saved_before_the_watch_are_left_alone(home, tmp_path):
    import os
    old = tmp_path / "vetoes.html"
    old.write_text("<p>veto</p>", encoding="utf-8")
    os.utime(old, (1_000_000, 1_000_000))
    # Windows also counts a file's creation time (browsers that stamp the server's date), which
    # cannot be set back, so the watch here starts a little after the file was made
    import time
    w = savequeue.Watch(paths(), _targets()[:1], lambda s: None, places=[tmp_path], clock=lambda: time.time() + 10)
    w.scan()
    assert w.items[0]["status"] == "waiting"
