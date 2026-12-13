"""Who grows the most endpoints, against a copy of the sample warehouse with food tonnes and live animals
added for a few countries."""

import shutil
from datetime import date

import duckdb
import pytest
from fastapi.testclient import TestClient

from worldmodel_api import core, main
from worldmodel_api.warehouse import SAMPLE, Warehouse


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    db = tmp_path / "w.duckdb"
    shutil.copy(SAMPLE, db)
    con = duckdb.connect(str(db))
    con.execute("INSERT INTO vintages VALUES ('foodtest', 'v1', 'v1', now(), 'x', 0, 'test', true)")
    for i, unit in (("food_prod_t", "t"), ("food_animals_head", "head")):
        con.execute("DELETE FROM indicators WHERE indicator_id = ?", [i])
        con.execute("INSERT INTO indicators (indicator_id, name, domain, unit, decimals, frequency) VALUES (?, ?, 'land', ?, 0, 'A')", [i, i, unit])
        con.execute("DELETE FROM indicator_sources WHERE indicator_id = ?", [i])
        con.execute("INSERT INTO indicator_sources VALUES (?, 'foodtest', ?, 1, 0, '')", [i, i])
    obs = [
        ("CHN", "food_prod_t", 2024, "01352", 2_153_480), ("NZL", "food_prod_t", 2024, "01352", 667_792), ("ITA", "food_prod_t", 2024, "01352", 463_910),
        ("NZL", "food_prod_t", 1975, "01352", 20_000), ("ITA", "food_prod_t", 1975, "01352", 5_000),
        ("ITA", "food_prod_t", 1995, "01352", 300_000), ("NZL", "food_prod_t", 1995, "01352", 200_000),
        ("USA", "food_prod_t", 2024, "0112", 377e6), ("CHN", "food_prod_t", 2024, "0112", 295e6), ("NZL", "food_prod_t", 2024, "0112", 200_000),
        ("NZL", "food_prod_t", 2023, "22211", 1_400_000), ("IND", "food_prod_t", 2023, "22211", 1_328_860),
        ("AUS", "food_prod_t", 2024, "02941", 281_000), ("CHN", "food_prod_t", 2024, "02941", 364_481), ("NZL", "food_prod_t", 2024, "02941", 124_951),
        ("CHN", "food_animals_head", 2024, "02122", 183e6), ("AUS", "food_animals_head", 2024, "02122", 79e6), ("NZL", "food_animals_head", 2024, "02122", 23.6e6),
    ]
    con.executemany("INSERT INTO observations (entity_id, indicator_id, period_start, freq, breakdown, variant, source_id, vintage, value, status) "
                    "VALUES (?, ?, ?, 'A', ?, 'central', 'foodtest', 'v1', ?, 'E')",
                    [(e, i, date(y, 1, 1), f"item={c}", v) for e, i, y, c, v in obs])
    con.close()
    core.warehouse = Warehouse(str(db))
    yield TestClient(main.app)
    core.warehouse = Warehouse(str(SAMPLE))


def test_leaders_crops(client):
    got = client.get("/api/v1/food/leaders?kind=crop").json()
    by = {i["id"]: i for i in got["items"]}
    assert set(by) == {"01352", "0112"}  # wool is an animal product, milk powder a made food
    kiwi = by["01352"]
    assert kiwi["name"] == "Kiwifruit" and kiwi["family"] == "fruit" and kiwi["year"] == 2024
    assert [t["id"] for t in kiwi["top"]] == ["CHN", "NZL", "ITA"] and kiwi["home"]["rank"] == 2
    assert kiwi["world"] == pytest.approx(2_153_480 + 667_792 + 463_910)
    assert got["items"][0]["id"] == "0112"  # biggest first
    assert got["countries"]["NZL"]["name"] and "fruit" in got["families"]


def test_leaders_other_kinds(client):
    made = client.get("/api/v1/food/leaders?kind=made").json()
    assert made["items"][0]["id"] == "22211" and made["items"][0]["year"] == 2023 and made["items"][0]["home"]["rank"] == 1
    live = client.get("/api/v1/food/leaders?kind=live").json()
    assert live["unit"] == "head" and live["items"][0]["name"] == "Sheep" and live["items"][0]["home"]["rank"] == 3
    animal = client.get("/api/v1/food/leaders?kind=animal").json()
    assert [i["name"] for i in animal["items"]] == ["Wool"]
    every = client.get("/api/v1/food/leaders?kind=all").json()
    assert {i["kind"] for i in every["items"]} == {"crop", "animal", "made"}
    assert client.get("/api/v1/food/leaders?kind=fish").status_code == 422


def test_leaders_year_and_podium(client):
    old = client.get("/api/v1/food/leaders?kind=crop&year=1975").json()
    assert old["year"] == 1975 and old["items"][0]["top"][0]["id"] == "NZL"
    pod = client.get("/api/v1/food/podium").json()
    got = {r["name"]: r["rank"] for r in pod["rows"]}
    assert got["Whole milk powder"] == 1 and got["Kiwifruit"] == 2 and got["Wool"] == 3 and got["Sheep"] == 3
    assert pod["rows"][0]["name"] == "Whole milk powder"


def test_item_history(client):
    got = client.get("/api/v1/food/item/01352").json()
    assert [r["id"] for r in got["runs"]] == ["NZL", "ITA", "CHN"]
    assert got["runs"][0]["from"] == 1975 and got["years"][-1]["home_rank"] == 2
    assert client.get("/api/v1/food/item/02122?live=true").json()["unit"] == "head"
