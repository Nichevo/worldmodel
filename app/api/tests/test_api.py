"""API against the sample warehouse that ships in app/sample/."""

import pytest
from fastapi.testclient import TestClient

from worldmodel_api import main
from worldmodel_api.warehouse import SAMPLE, Warehouse
from worldmodel_api import core


@pytest.fixture(scope="module")
def client():
    core.warehouse = Warehouse(str(SAMPLE))
    return TestClient(main.app)


def test_meta_says_sample(client):
    m = client.get("/api/v1/meta").json()
    assert m["is_sample"] and m["schema_version"].startswith("1.")


def test_profile_and_series(client):
    prof = {r["indicator_id"]: r for r in client.get("/api/v1/entities/NZL/profile").json()}
    assert prof["pop_total"]["value"] > 4e6
    pop = prof["pop_total"]  # headline tile extras: ten-year trend, rank among countries, which way is better
    assert 2 <= len(pop["trend"]) <= 11 and pop["trend"][-1][0] == int(pop["period"])
    assert pop["rank"] and pop["of"] > 100 and pop["rank"] <= pop["of"]
    assert pop["better"] == "neither" and prof["life_expectancy"]["better"] == "higher"
    rows = client.get("/api/v1/series", params={"indicator": "tfr", "entities": "JPN,eu", "start": 2000, "end": 2030}).json()["rows"]
    assert {r["entity_id"] for r in rows} == {"JPN", "eu"}
    assert any(r["status"] == "P" for r in rows)
    assert all(r["is_aggregate"] for r in rows if r["entity_id"] == "eu")


def test_search_uses_synonyms(client):
    hits = client.get("/api/v1/search", params={"q": "UK"}).json()
    assert hits[0]["id"] == "GBR"
    assert client.get("/api/v1/search", params={"q": "fertility"}).json()[0]["id"] == "tfr"


def test_search_keeps_room_for_figures_and_reads_every_word(client):
    find = lambda q: client.get("/api/v1/search", params={"q": q}).json()
    land = find("land")  # in the name of ten countries and more
    assert {h["kind"] for h in land[:10]} == {"entity", "indicator"} and land[0]["unit"] == "km"
    assert [h["score"] for h in land] == sorted(h["score"] for h in land)
    assert find("inflation")[0]["id"] == "inflation"
    assert find("gdp person")[0]["id"].startswith("gdp_")  # GDP per person: the words need not touch
    assert find("georgia")[0]["id"] == "GEO"
    region = find("auckland")[0]
    assert (region["id"], region["within"]) == ("NZ-AUK", "New Zealand")
    assert find("100%") == [] and find("a_b") == [] and find("  ") == []  # % and _ are plain letters


def test_map_and_pyramid(client):
    rows = client.get("/api/v1/map", params={"indicator": "pop_total", "year": 2023}).json()["rows"]
    assert len(rows) >= 200
    # A year with no figures yet: `back` fills each country with its latest earlier one.
    assert client.get("/api/v1/map", params={"indicator": "gdp_growth", "year": 2060}).json()["rows"] == []
    filled = client.get("/api/v1/map", params={"indicator": "gdp_growth", "year": 2060, "back": 50}).json()["rows"]
    assert len(filled) > 100 and all(r["year"] <= 2025 for r in filled)
    assert len({r["entity_id"] for r in filled}) == len(filled)
    pyr = client.get("/api/v1/pyramid", params={"entity": "JPN", "year": 2020}).json()
    assert len(pyr["groups"]) == 21 and pyr["groups"][0]["age"] == "0-4"


def test_streams_formats(client):
    js = client.get("/api/v1/streams/nz-population").json()
    assert js["rows"] and js["stream"]["indicator"] == "pop_total"
    csv = client.get("/api/v1/streams/nz-population", params={"format": "csv"})
    assert csv.text.startswith("entity_id,")
    assert client.get("/api/v1/streams/nope").status_code == 404


def test_bad_warehouse_is_refused(tmp_path):
    import duckdb
    bad = tmp_path / "old.duckdb"
    con = duckdb.connect(str(bad))
    con.execute("CREATE TABLE meta AS SELECT 'schema_version' AS key, '0.1.0' AS value")
    con.close()
    from worldmodel_api.warehouse import WarehouseError
    with pytest.raises(WarehouseError):
        Warehouse(str(bad)).current()


def test_datasets_summarise_each_source(client):
    found = {d["source_id"]: d for d in client.get("/api/v1/datasets").json()}
    wpp = found["un_wpp"]
    assert wpp["latest_vintage"]["vintage"] == "2024"
    tfr = next(i for i in wpp["indicators"] if i["indicator_id"] == "tfr")
    assert tfr["countries"] >= 200 and tfr["first_year"] <= 1950 and tfr["last_year"] >= 2100
    assert found["owid_grapher"]["latest_vintage"] is None and found["owid_grapher"]["indicators"] == []
    assert found["world_bank_wdi"]["latest_vintage"] and len(found["world_bank_wdi"]["indicators"]) > 100


def test_pyramid_falls_back_to_the_latest_earlier_year(client):
    pyr = client.get("/api/v1/pyramid", params={"entity": "JPN", "year": 2022}).json()
    assert pyr["year"] == 2020 and len(pyr["groups"]) == 21
    early = client.get("/api/v1/pyramid", params={"entity": "JPN", "year": 1900}).json()
    assert early["year"] == early["years_available"][0]


def test_layouts_save_list_delete(client, tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path))
    assert client.get("/api/v1/layouts").json() == []
    saved = client.put("/api/v1/layouts/Fertility across time", json={"query": "?l=4&p=map.tfr.1970"}).json()
    assert saved["query"] == "l=4&p=map.tfr.1970"
    client.put("/api/v1/layouts/Fertility across time", json={"query": "l=2h&p=map.tfr"})
    listed = client.get("/api/v1/layouts").json()
    assert [r["name"] for r in listed] == ["Fertility across time"] and listed[0]["query"] == "l=2h&p=map.tfr"
    assert (tmp_path / "layouts.json").exists()
    assert client.delete("/api/v1/layouts/Fertility across time").status_code == 200
    assert client.delete("/api/v1/layouts/Fertility across time").status_code == 404
    assert client.put("/api/v1/layouts/%20", json={"query": "l=1"}).status_code == 422


def test_memberships_by_type_and_group(client):
    continents = client.get("/api/v1/memberships", params={"type": "continent"}).json()
    by_member = {r["member_id"]: r["group_id"] for r in continents}
    assert by_member["NZL"] == "oceania" and by_member["FRA"] == "europe"
    eu = {r["member_id"] for r in client.get("/api/v1/memberships", params={"group": "eu"}).json()}
    assert "FRA" in eu and "GBR" not in eu
    assert client.get("/api/v1/memberships").status_code == 400


def test_settings_are_checked_and_saved(client, tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path))
    s = client.get("/api/v1/settings").json()["settings"]
    assert s["click_mode"] == "popup" and s["disk_limit_gb"] == 200 and s["numbeo_daily"] == 20
    s = client.put("/api/v1/settings", json={"click_mode": "select", "numbeo_daily": 9999, "nonsense": 1,
                                             "disk_limit_gb": "250"}).json()["settings"]
    assert s["click_mode"] == "select" and s["numbeo_daily"] == 200 and s["disk_limit_gb"] == 250
    assert "nonsense" not in s
    assert client.put("/api/v1/settings", json={"click_mode": "wobble"}).json()["settings"]["click_mode"] == "select"
    assert client.put("/api/v1/settings", json={"profile_average": "g20"}).json()["settings"]["profile_average"] == "g20"
    assert client.put("/api/v1/settings", json={"profile_average": "a b;"}).json()["settings"]["profile_average"] == "g20"
    got = client.put("/api/v1/settings", json={"profile_charts": "tfr, co2_per_capita,bad id,tfr,ratio:a/b"}).json()["settings"]
    assert got["profile_charts"] == "tfr,co2_per_capita"  # order kept, repeats and bad ids dropped


def test_indicator_switches(client, tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path))
    inds = {i["indicator_id"]: i for i in client.get("/api/v1/indicators").json()}
    assert inds["tfr"]["enabled"] and inds["tfr"]["countries"] >= 200
    assert inds["tfr"]["sources"][0]["licence"]
    client.put("/api/v1/indicator-switches", json={"tfr": False})
    assert not client.get("/api/v1/indicators/tfr").json()["enabled"]
    assert client.put("/api/v1/indicator-switches", json={"nope": True}).status_code == 404
    client.delete("/api/v1/indicator-switches")
    assert client.get("/api/v1/indicators/tfr").json()["enabled"]


def test_history_log_star_note_clear(client, tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path))
    a = client.post("/api/v1/history", json={"kind": "page", "title": "New Zealand", "url": "/entity/NZL",
                                             "entity": "NZL"}).json()["entry"]
    again = client.post("/api/v1/history", json={"kind": "page", "title": "New Zealand", "url": "/entity/NZL",
                                                 "entity": "NZL"}).json()["entry"]
    assert again["id"] == a["id"]  # the same page twice in a row is one entry
    client.post("/api/v1/history", json={"kind": "view", "title": "Map: fertility", "url": "/?p=map.tfr"})
    assert client.post("/api/v1/history", json={"kind": "bogus", "title": "x"}).status_code == 422
    listed = client.get("/api/v1/history").json()
    assert [e["kind"] for e in listed] == ["view", "page"]
    assert [e["title"] for e in client.get("/api/v1/history", params={"q": "zealand"}).json()] == ["New Zealand"]
    client.patch(f"/api/v1/history/{a['id']}", json={"star": True, "note": "check migration"})
    starred = client.get("/api/v1/history", params={"starred": True}).json()
    assert len(starred) == 1 and starred[0]["note"] == "check migration"
    assert client.get("/api/v1/history/interest").json()[0]["entity_id"] == "NZL"
    assert client.delete("/api/v1/history").json()["deleted"] == 1  # the starred entry stays
    assert len(client.get("/api/v1/history").json()) == 1
    client.put("/api/v1/settings", json={"history_paused": True})
    assert client.post("/api/v1/history", json={"kind": "page", "title": "Paused"}).json()["entry"] is None


def test_popup_and_map_range(client):
    p = client.get("/api/v1/popup", params={"entity": "NZL", "indicator": "tfr", "year": 2023}).json()
    assert p["value"] and 1 <= p["rank"] <= p["of"] and p["region"]["entity_id"] == "australia-and-new-zealand"
    assert p["change10"]["from_year"] == 2013 and p["series"]["world"] and p["series"]["region"]
    r = client.get("/api/v1/map/range", params={"indicator": "tfr", "start": 2000, "end": 2023}).json()
    assert r["years"][0] == 2000 and r["years"][-1] == 2023 and len(r["rows"]["NZL"]) == 24


def test_storage_free_up_and_refresh_log(client, tmp_path, monkeypatch):
    home = tmp_path / "var"
    monkeypatch.setenv("WORLDMODEL_HOME", str(home))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    for stamp in ("20260101T000000Z", "20260201T000000Z", "20260301T000000Z"):
        d = home / "raw" / "un_wpp" / "2024" / stamp
        d.mkdir(parents=True)
        (d / "file.csv").write_bytes(b"x" * 1000)
    (home / "user").mkdir()
    (home / "user" / "settings.json").write_text('{"disk_limit_gb": 1, "drive_free_warn_gb": 0}')
    st = client.get("/api/v1/storage").json()
    raw = next(c for c in st["categories"] if c["key"] == "raw")
    assert raw["bytes"] == 3000 and st["freeable"] == 1000 and st["level"] == "ok"
    assert st["limits"][0]["limit"] == 1024 ** 3
    done = client.post("/api/v1/storage/free-up").json()
    assert done["removed"] == ["raw/un_wpp/2024/20260101T000000Z"] and done["freed_bytes"] == 1000
    reports = home / "warehouse" / "reports"
    reports.mkdir(parents=True)
    (reports / "20260301T000000Z.md").write_text("# Build x\n\nResult: passed, live\n\n| a | b | pass | d |\n")
    log = client.get("/api/v1/refresh-log").json()
    assert log[0]["build_id"] == "20260301T000000Z" and log[0]["checks"]["pass"] == 1 and log[0]["backfilled"]
    assert client.get("/api/v1/problems").json() == []  # one passing build: nothing to report
    (reports / "20260302T000000Z.md").write_text(
        "# Build y\n\nResult: FAILED, not swapped in\n\n| dbt:unique_combination_observations_x | dbt_test | fail | 2 failing row(s) |\n")
    got = client.get("/api/v1/problems").json()
    assert [(p["title"], p["times"], p["open"]) for p in got] == [("Duplicate rows", 1, True)]


def test_whatif_defaults_match_un_and_levers_move_it(client):
    base = client.get("/api/v1/whatif", params={"entity": "NZL"}).json()
    assert base["base_year"] == 2023 and base["years"][-1] == 2100
    assert base["scenario"] == base["baseline"]  # defaults are the UN projection exactly
    assert base["baseline"][0] == pytest.approx(5_172_836, rel=1e-3)
    low = client.get("/api/v1/whatif", params={"entity": "NZL", "tfr": -0.5, "phase": 5}).json()
    assert low["scenario"][-1] < 0.85 * low["baseline"][-1]
    assert low["inputs"]["tfr"]["scenario"][10] == pytest.approx(low["inputs"]["tfr"]["baseline"][10] - 0.5)
    first, last = low["summary"][0], low["summary"][-1]
    assert first["year"] == 2023 and last["year"] == 2100
    assert last["scenario"]["share_65_plus"] > last["baseline"]["share_65_plus"]
    shut = client.get("/api/v1/whatif", params={"entity": "NZL", "mig": 0}).json()
    assert shut["scenario"][-1] < base["baseline"][-1]
    py = low["pyramids"]["2050"]
    assert len(py["scenario"]["male"]) == 21 and sum(py["scenario"]["male"][:4]) < sum(py["baseline"]["male"][:4])
    assert client.get("/api/v1/whatif", params={"entity": "NZL", "mig": 9}).status_code == 422
    assert client.get("/api/v1/whatif", params={"entity": "nowhere"}).status_code == 404


def test_track_record_and_variants(client):
    tr = client.get("/api/v1/track-record", params={"entity": "NZL"}).json()
    assert tr["releases"] == ["2015-04"] and tr["paths"][0]["points"][0][0] == 2014
    assert tr["stats"] == []  # the sample holds one release: nothing to score yet
    assert client.get("/api/v1/track-record", params={"indicator": "tfr"}).status_code == 422
    rows = client.get("/api/v1/series", params={"indicator": "tfr", "entities": "NZL", "variant": "central,low",
                                                "start": 2020, "end": 2021}).json()["rows"]
    assert {r["variant"] for r in rows} == {"central"}  # the sample has no ranges; the filter still works
    assert {s["name"] for s in client.get("/api/v1/streams").json()} >= {"world-population-forecast"}
    assert client.get("/api/v1/streams/world-population-forecast").json()["rows"]


def test_source_comparison(client):
    inds = {i["indicator_id"]: i for i in client.get("/api/v1/sources/indicators").json()}
    assert [s["source_id"] for s in inds["pop_total"]["sources"]] == ["un_wpp", "world_bank_wdi", "cia_factbook"]
    assert inds["gdp_growth"]["countries"] > 150 and inds["gdp_growth"]["differing"] > 0
    cmp = client.get("/api/v1/sources/compare", params={"indicator": "gdp_growth", "entity": "ARG"}).json()
    assert [s["source_id"] for s in cmp["sources"]] == ["imf_weo", "world_bank_wdi", "cia_factbook"]
    assert cmp["differences"] and {d["source_b"] for d in cmp["differences"]} == {"world_bank_wdi", "cia_factbook"}
    div = client.get("/api/v1/sources/divergence", params={"indicator": "gdp_growth", "flagged": True}).json()
    assert div and all(d["flagged"] for d in div) and div[0]["rel"] >= div[-1]["rel"]
    nzl = client.get("/api/v1/sources/divergence", params={"entity": "NZL"}).json()
    assert {d["indicator_id"] for d in nzl} >= {"pop_total", "gdp_growth"} and nzl[0]["entity_name"] == "New Zealand"


def test_world_bank_indicators_and_income_groups(client):
    inds = {i["indicator_id"]: i for i in client.get("/api/v1/indicators").json()}
    assert inds["military_spending_gdp"]["enabled"]
    assert not any(i["enabled"] for k, i in inds.items() if k.startswith("wdi_"))
    assert any(k.startswith("wdi_") for k in inds)
    assert inds["renewables_share_elec"]["enabled"]
    groups = {e["entity_id"] for e in client.get("/api/v1/entities", params={"type": "income_group"}).json()}
    assert groups == {"income-high", "income-upper-middle", "income-lower-middle", "income-low"}
    rows = client.get("/api/v1/series", params={"indicator": "pop_total", "entities": "income-low", "start": 2020,
                                                "end": 2020}).json()["rows"]
    assert rows and rows[0]["value"] > 1e8


def test_events_filters_and_your_own_milestones(client, tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path))
    jpn = client.get("/api/v1/events", params={"entities": "JPN", "kinds": "sport,disaster"}).json()
    # one quake that EM-DAT and Wikidata both list: Wikidata's name, EM-DAT's figures
    quakes = [e for e in jpn if e["kind"] == "disaster"]
    assert {e["title"] for e in jpn} >= {"2002 FIFA World Cup"} and [(e["source_id"], e["deaths"]) for e in quakes] == [("emdat", 19846)]
    assert "2011" in quakes[0]["title"] and quakes[0]["url"].startswith("https://www.wikidata.org/")
    assert all(e["entity_id"] == "JPN" and e["kind"] in ("sport", "disaster") for e in jpn)
    assert all((e["end_date"] or e["start_date"]) >= "2000" for e in client.get("/api/v1/events", params={"start": "2000"}).json())
    kinds = {k["kind"]: k for k in client.get("/api/v1/events/kinds").json()}
    assert kinds["recession"]["sources"] == ["worldmodel"] and "user" not in kinds

    bad = client.post("/api/v1/milestones", json={"entity_id": "NZL", "title": "x", "start_date": "soon"})
    assert bad.status_code == 422
    m = client.post("/api/v1/milestones", json={"entity_id": "NZL", "title": "Reserve Bank Act", "start_date": "1989-12-20",
                                                "note": "inflation targeting starts"}).json()
    got = client.get("/api/v1/events", params={"entities": "NZL", "kinds": "user"}).json()
    assert [(e["title"], e["source_id"], e["detail"]) for e in got] == [("Reserve Bank Act", "user", "inflation targeting starts")]
    client.put(f"/api/v1/milestones/{m['id']}", json={**m, "title": "Reserve Bank of New Zealand Act"})
    assert client.get("/api/v1/milestones").json()[0]["title"] == "Reserve Bank of New Zealand Act"
    assert client.delete(f"/api/v1/milestones/{m['id']}").json() == {"deleted": m["id"]}
    assert client.get("/api/v1/milestones").json() == []


def test_around_the_event_lines_up_years(client):
    a = client.get("/api/v1/around", params={"indicator": "gdp_growth", "kind": "recession", "entity": "NZL",
                                              "before": 3, "after": 2}).json()
    assert a["offsets"] == [-3, -2, -1, 0, 1, 2] and a["mode"] == "value" and a["n"] >= 2
    first = a["events"][0]
    assert first["values"][3] < 0  # the recession year itself
    assert first["diff"][3] == pytest.approx(first["values"][3] - first["compare"][3], abs=1e-3)
    idx = client.get("/api/v1/around", params={"indicator": "gdp_usd", "kind": "sport", "q": "World Cup"}).json()
    assert idx["mode"] == "index" and all(e["values"][idx["offsets"].index(-1)] == 100 for e in idx["events"])
    assert client.get("/api/v1/around", params={"indicator": "gdp_growth", "kind": "nothing"}).status_code == 404


def test_your_ratios_work_like_indicators(client, tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path))
    bad = client.post("/api/v1/ratios", json={"name": "x", "numerator": "nope", "denominator": "pop_total"})
    assert bad.status_code == 422 and "numerator" in bad.json()["detail"]
    r = client.post("/api/v1/ratios", json={"name": "Coal power per person", "numerator": "coal_electricity",
                                            "denominator": "pop_total", "multiplier": 1e9, "unit": "kWh", "decimals": 0}).json()
    assert r["id"] == "my_coal_power_per_person"
    ind = client.get(f"/api/v1/indicators/{r['id']}").json()
    assert ind["domain"] == "Your ratios" and ind["available"] and ind["ratio"]["denominator"] == "pop_total"
    assert {s["source_id"] for s in ind["sources"]} == {"owid_energy", "un_wpp"}
    # The series is numerator / denominator x multiplier, year by year.
    got = {x["period"][:4]: x["value"] for x in client.get("/api/v1/series", params={
        "indicator": r["id"], "entities": "NZL", "start": 2015, "end": 2020}).json()["rows"]}
    coal = {x["period"][:4]: x["value"] for x in client.get("/api/v1/series", params={
        "indicator": "coal_electricity", "entities": "NZL", "start": 2015, "end": 2020}).json()["rows"]}
    pop = {x["period"][:4]: x["value"] for x in client.get("/api/v1/series", params={
        "indicator": "pop_total", "entities": "NZL", "start": 2015, "end": 2020}).json()["rows"]}
    assert got and all(abs(got[y] - coal[y] / pop[y] * 1e9) < 1e-6 * got[y] for y in got)
    # It maps like any indicator, and goes away when deleted.
    assert len(client.get("/api/v1/map", params={"indicator": r["id"], "year": 2020}).json()["rows"]) > 100
    assert client.delete(f"/api/v1/ratios/{r['id']}").status_code == 200
    assert client.get(f"/api/v1/indicators/{r['id']}").status_code == 404


def test_partners_in_and_out(client):
    into = client.get("/api/v1/partners", params={"indicator": "migrant_stock_by_origin", "entity": "NZL", "direction": "in"}).json()
    assert into["year"] == into["years"][-1] and len(into["rows"]) == 10
    assert into["rows"][0]["value"] >= into["rows"][-1]["value"] and into["total"] > sum(r["value"] for r in into["rows"]) * 0.9
    assert "GBR" in {r["entity_id"] for r in into["rows"]}
    out = client.get("/api/v1/partners", params={"indicator": "migrant_stock_by_origin", "entity": "NZL", "direction": "out",
                                                 "year": 2000, "limit": 3}).json()
    assert out["year"] == 2000 and out["rows"][0]["entity_id"] == "AUS" and out["rows"][0]["name"] == "Australia"
    none = client.get("/api/v1/partners", params={"indicator": "pop_total", "entity": "NZL"}).json()
    assert none["rows"] == [] and none["year"] is None


def test_map_layers(client):
    listed = {r["layer_id"]: r for r in client.get("/api/v1/layers").json()}
    assert {"plate_boundaries", "active_faults", "volcanoes"} <= set(listed)
    assert listed["volcanoes"]["kind"] == "point" and listed["volcanoes"]["feature_count"] > 900
    r = client.get("/api/v1/layers/plate_boundaries")
    assert r.headers["content-type"].startswith("application/geo+json") and r.json()["type"] == "FeatureCollection"
    assert client.get("/api/v1/layers/nothing").status_code == 404


def test_statistical_forecast(client):
    f = client.get("/api/v1/forecast", params={"indicator": "pop_total", "entity": "NZL", "horizon": 5}).json()
    assert f["transform"] == "log" and len(f["points"]) == 5 and f["points"][0]["year"] == f["history_end"] + 1
    p = f["points"][-1]
    assert p["lo95"] < p["lo80"] < p["mean"] < p["hi80"] < p["hi95"]
    assert f["model"] in {m["id"] for m in f["models"]} and f["backtest"]
    g = client.get("/api/v1/forecast", params={"indicator": "gdp_growth", "entity": "NZL"}).json()
    assert g["transform"] == "none" and any(o["source_id"] == "imf_weo" for o in g["official"])
    widths = [x["hi80"] - x["lo80"] for x in g["points"]]
    assert widths == sorted(widths)  # ranges never narrow further out
    assert client.get("/api/v1/forecast", params={"indicator": "pop_total", "entity": "NZL", "model": "x"}).status_code == 422
    v = client.post("/api/v1/forecast/values", json={"years": list(range(2000, 2012)), "values": [float(i) for i in range(12)],
                                                    "horizon": 3}).json()
    assert v["points"][-1]["mean"] == pytest.approx(14, abs=0.5)


def test_forecasters_compared(client):
    best = client.get("/api/v1/track-record/compare", params={"indicator": "gdp_growth", "entity": "NZL"}).json()
    by = {f["source_id"]: f for f in best["forecasters"]}
    assert by["worldmodel"]["this_year"]["n"] > 5 and by["imf_weo"]["this_year"]["n"] == 0
    tr = client.get("/api/v1/track-record", params={"entity": "NZL", "source": "imf_weo"}).json()
    assert tr["seasons"] == ["April"] and tr["source_name"]


def test_whatif_constant_fertility(client):
    held = client.get("/api/v1/whatif", params={"entity": "NZL", "hold": True}).json()
    tfr = held["inputs"]["tfr"]["scenario"]
    assert tfr[0] == pytest.approx(tfr[-1]) and held["levers"]["hold"] == 1
    assert held["scenario"][-1] != held["baseline"][-1]


def test_topics_and_ranking(client):
    topics = {t["id"]: t for t in client.get("/api/v1/topics").json()}
    assert {"population", "economy", "ai"} <= set(topics) and "tfr" in topics["population"]["indicators"]
    assert "ai_use_population" in topics["ai"]["missing"]  # not in the sample
    r = client.get("/api/v1/indicators/tfr/ranking", params={"year": 2020}).json()
    assert r["year"] == 2020 and r["rows"][0]["rank"] == 1 and r["rows"][0]["value"] >= r["rows"][-1]["value"]
    assert r["world"]["entity_id"] == "world"
    # each country's continent, for the value-band and share-of-world pictures (Americas split in two)
    where = {x["entity_id"]: x["continent"] for x in r["rows"]}
    assert where.get("NZL") == "Oceania" and where.get("USA") == "North America"
    assert where.get("BRA", "South America") == "South America"


def test_indicator_change_between_years(client):
    r = client.get("/api/v1/indicators/pop_total/change", params={"start": 2025, "end": 2050}).json()
    assert r["start"] == 2025 and r["end"] == 2050 and len(r["rows"]) > 150
    pcts = [x["pct"] for x in r["rows"] if x["pct"] is not None]
    assert pcts == sorted(pcts, reverse=True)
    assert r["world"]["entity_id"] == "world" and r["world"]["change"] > 0 and r["world"]["projected"]
    assert r["growing"] + r["shrinking"] <= len(r["rows"]) and r["shrinking"] > 10
    nz = next(x for x in r["rows"] if x["entity_id"] == "NZL")
    assert nz["to"] - nz["from"] == pytest.approx(nz["change"]) and nz["continent"] == "Oceania"
    assert any(g["entity_id"] == "europe" for g in r["groups"])
    # among a group and only big countries
    eu = client.get("/api/v1/indicators/pop_total/change", params={"start": 2025, "end": 2050, "among": "eu", "min_people": 5e6}).json()
    assert 5 < len(eu["rows"]) <= 27 and "DEU" in {x["entity_id"] for x in eu["rows"]} and "MLT" not in {x["entity_id"] for x in eu["rows"]}
    big = client.get("/api/v1/indicators/pop_total/change", params={"start": 2025, "end": 2050, "min_people": 1e7, "keep": "NZL"}).json()
    assert "NZL" in {x["entity_id"] for x in big["rows"]} and "IRL" not in {x["entity_id"] for x in big["rows"]}
    # default years: last estimate year to 25 years on
    d = client.get("/api/v1/indicators/pop_total/change").json()
    assert d["start"] == d["last_estimate_year"] and d["end"] == d["start"] + 25
    assert client.get("/api/v1/indicators/pop_total/change", params={"start": 2020, "end": 2020}).status_code == 422


def test_query_cursor_reused_on_a_request_thread(client):
    """rows() keeps its cursor for the next query on the same request thread (making one lays the
    estimates over series), and takes a new one when the warehouse changes."""
    import threading

    got = {}

    def run():
        core.rows("SELECT 1")
        got["a"] = core._reuse.kept[1]
        core.rows("SELECT 2")
        got["b"] = core._reuse.kept[1]
        core.warehouse = Warehouse(str(SAMPLE))
        core.rows("SELECT 3")
        got["c"] = core._reuse.kept[1]

    t = threading.Thread(target=run, name="AnyIO worker thread")
    t.start()
    t.join()
    assert got["a"] is got["b"] and got["c"] is not got["a"]
    assert not hasattr(core._reuse, "kept")  # other threads keep nothing


def test_query_error_leaves_the_cursor_usable(client):
    import threading

    import duckdb

    out = {}

    def run():
        try:
            core.rows("SELECT * FROM no_such_table")
        except duckdb.Error:
            out["failed"] = True
        out["after"] = core.rows("SELECT 42 AS x")

    t = threading.Thread(target=run, name="AnyIO worker thread")
    t.start()
    t.join()
    assert out == {"failed": True, "after": [{"x": 42}]}
