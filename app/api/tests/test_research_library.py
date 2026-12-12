"""Research notes across the app: the library page, where each place key points, our own results beside the studies,
the monthly OpenAlex link check (with a fake fetcher), and that every note the web pages ask for exists."""

import re
from pathlib import Path

import httpx
import pytest
from worldmodel_contract import research as R

from worldmodel_api import research, research_check

WEB = Path(__file__).resolve().parents[2] / "web"


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))


def test_contract_research_is_valid():
    assert R.validate() == []


def test_places_have_words_links_and_areas():
    p = research.place("episode.gfc")
    assert p["href"] == "/episodes/gfc" and p["area"] == "Money and crises"
    assert research.place("forecast.recession.slope")["href"].startswith("/outlook")
    assert research.place("term.base_rate")["href"] == "/glossary#base_rate"
    assert research.place("pressure.drought")["label"].endswith("(drought)")
    assert research.place("odd.thing")["area"] == "Other"
    for k in R.keys():
        assert research.place(k)["area"] in research.AREAS


def test_library_lists_every_study_with_where_it_is_used():
    lib = research.library({"checked": "2026-12-01T00:00:00+00:00", "works": {"reinhart2009": {"cited_by": 5000}}})
    assert len(lib["studies"]) == len(R.studies())
    assert lib["claims"] == len(R.claims()) and lib["places"] == len(R.keys())
    assert all(s["used"] for s in lib["studies"]), "every study is cited by at least one note"
    assert set(lib["areas"]) <= set(research.AREAS)
    rr = next(s for s in lib["studies"] if s["id"] == "reinhart2009")
    assert rr["check"]["cited_by"] == 5000
    years = [s["year"] for s in lib["studies"]]
    assert years == sorted(years, reverse=True)


def test_credit_before_crises():
    boom = {y: 50 + (8 * (y - 2004) if 2004 <= y <= 2007 else 0) for y in range(1990, 2020)}
    credit = {f"C{i}": dict(boom) for i in range(6)} | {"FLAT": {y: 40.0 for y in range(1990, 2020)}}
    out = research.credit_before_crises(credit, {f"C{i}": [2008] for i in range(6)})
    assert out and out["n"] == 6 and out["before"] == 24 and out["other"] == 0
    assert out["share_big_before"] == 1
    assert research.credit_before_crises({}, {}) is None


def _resp(code: int, data: dict | None = None) -> httpx.Response:
    return httpx.Response(code, json=data or {}, request=httpx.Request("GET", "https://example.org"))


def test_openalex_check_reads_citations_and_free_copies():
    st = R.studies()
    doi_id = next(sid for sid, s in st.items() if s.get("doi"))
    doi = st[doi_id]["doi"]
    asked = []

    def get(url, params):
        asked.append(url)
        if url == research_check.OPENALEX:
            return _resp(200, {"results": [{"doi": f"https://doi.org/{doi.upper()}", "cited_by_count": 42,
                                            "best_oa_location": {"landing_page_url": "https://free.example/copy"}}]})
        return _resp(404)

    out = research_check.run(get=get, pause=0)
    assert out["note"] is None
    assert out["works"][doi_id] == {"cited_by": 42, "oa_url": "https://free.example/copy", "checked": out["works"][doi_id]["checked"],
                                    "broken": False}
    no_doi = [sid for sid, s in st.items() if not s.get("doi")]
    assert all(out["works"][sid]["broken"] for sid in no_doi)
    assert research_check.kept()["works"][doi_id]["cited_by"] == 42
    assert not research_check.due()


def test_openalex_check_stops_at_first_refusal():
    calls = []

    def get(url, params):
        calls.append(url)
        return _resp(429)

    out = research_check.run(get=get, pause=0)
    assert len(calls) == 1 and "429" in out["note"] and out["checked"] is None
    from datetime import datetime, timedelta, timezone
    assert not research_check.due()
    assert research_check.due(datetime.now(timezone.utc) + timedelta(days=2))


def test_every_note_the_web_asks_for_exists():
    keys = set(R.keys())
    found = set()
    for f in WEB.glob("**/*.tsx"):
        if "node_modules" in f.parts or ".next" in f.parts:
            continue
        for m in re.finditer(r'at="([a-z_]+\.[^"{}$]+)"', f.read_text(encoding="utf-8")):
            found.add(m.group(1))
    assert found, "the pages show research notes"
    missing = sorted(k for k in found if k not in keys)
    assert not missing, missing


def test_library_route_and_switch():
    from fastapi.testclient import TestClient

    from worldmodel_api import core, main, userdata
    from worldmodel_api.warehouse import SAMPLE, Warehouse
    core.warehouse = Warehouse(str(SAMPLE))
    userdata.save_settings({"research_check": False})
    c = TestClient(main.app)
    r = c.get("/api/v1/research/library").json()
    assert not r["off"] and len(r["studies"]) == len(R.studies())
    userdata.save_settings({"research_links": False, "research_check": False})
    assert c.get("/api/v1/research/library").json()["off"]


def test_own_results_read_the_back_tests(monkeypatch):
    from worldmodel_api import forecast_scores as FS
    research._own_cache.clear()
    monkeypatch.setattr(FS, "recession_backtest", lambda q, b, n: {"years": 20, "pooled": [
        {"h": 12, "group": "all", "n": 5000, "brier": 0.08, "base_brier": 0.1, "skill": 0.2, "events": 40,
         "mean_p_events": 0.3, "mean_p_none": 0.07}]})
    monkeypatch.setattr(FS, "nowcast_backtest", lambda q, b, n: {"pooled": [
        {"h": 0, "group": "all", "n": 300, "mae": 0.61, "cover": 0.78, "base": {"prev": {"mae": 0.9}}}]})
    r = research.ours(None, "b1", "forecast.recession.model")
    assert r["value"] == 0.2 and "5,000 country-months" in r["text"] and "better" in r["text"]
    n = research.ours(None, "b1", "forecast.nowcast.model")
    assert n["value"] == 0.61 and "0.90" in n["text"] and "78%" in n["text"]
