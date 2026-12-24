"""What is new for you: visits, first-seen marks, surprises, records, figure and place watches, boards and notes."""

import shutil
from datetime import date, datetime, timedelta, timezone

import duckdb
import pytest
from fastapi.testclient import TestClient

from worldmodel_api import core, main, placewatch, whatsnew
from worldmodel_api.warehouse import SAMPLE, Warehouse

PNG = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
       "YPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.setenv("WORLDMODEL_USER_DIR", str(tmp_path / "user"))
    return tmp_path


@pytest.fixture()
def client(home):
    db = home / "w.duckdb"
    shutil.copy(SAMPLE, db)
    core.warehouse = Warehouse(str(db))
    yield TestClient(main.app)
    core.warehouse = Warehouse(str(SAMPLE))


def _q(db):
    con = duckdb.connect(str(db), read_only=True)

    def q(sql, params=()):
        cur = con.execute(sql, list(params))
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    return q


def test_visits_same_visit_and_previous(home):
    t0 = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)
    assert whatsnew.visit(t0)["previous"] is None
    assert whatsnew.visit(t0 + timedelta(minutes=10))["previous"] is None  # the same visit
    v = whatsnew.visit(t0 + timedelta(hours=5))
    assert v["previous"] == whatsnew._iso(t0 + timedelta(minutes=10))
    assert whatsnew.since_of(None, t0 + timedelta(hours=5)) == v["previous"]
    assert whatsnew.since_of(3, t0).startswith("2026-11-28")


def test_first_seen_marks_old_then_new(home):
    t0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
    first = whatsnew._first_seen("x.json", {"a": "2026-10"}, t0)
    assert first["a"].startswith("2000")  # a new file calls nothing new
    t1 = t0 + timedelta(days=2)
    later = whatsnew._first_seen("x.json", {"a": "2026-11", "b": "2026-11"}, t1)
    assert later["a"] == whatsnew._iso(t1) and later["b"] == whatsnew._iso(t1)
    again = whatsnew._first_seen("x.json", {"a": "2026-11"}, t1 + timedelta(days=1))
    assert again["a"] == whatsnew._iso(t1)


def test_expected_and_surprise():
    exp = whatsnew.expected([2.0, 2.1, 2.0, 2.2, 2.1, 2.0, 2.1, 2.2, 2.1, 2.0, 2.1, 2.2], "%")
    assert exp and exp["lo"] < exp["mean"] < exp["hi"]
    assert whatsnew.surprise(exp["hi"] + 1, 2.1, exp) == "above"
    assert whatsnew.surprise(exp["lo"] - 1, 2.1, exp) == "below"
    assert whatsnew.surprise(exp["mean"], 2.1, exp) is None
    assert whatsnew.surprise(5.25, 5.5, {"mean": 5.5}, rate=True) == "cut"
    assert whatsnew.surprise(5.25, 5.5, {"mean": 5.3}, rate=True) is None
    assert whatsnew.surprise(5.75, 5.5, {"mean": 5.4}, rate=True) == "raised"


def test_check_figure_ops():
    pts = [{"v": 10.0 + i * 0.1, "p": str(2000 + i), "d": f"{2000 + i}-01-01"} for i in range(12)]
    assert placewatch.check_figure({"op": "above", "threshold": 11.05}, pts)["alert"] is True
    assert placewatch.check_figure({"op": "above", "threshold": 10.5}, pts)["alert"] is False  # crossed long ago
    assert placewatch.check_figure({"op": "below", "threshold": 11.05}, pts)["alert"] is False
    assert placewatch.check_figure({"op": "record"}, pts)["alert"] is True
    assert placewatch.check_figure({"op": "move", "threshold": 5}, pts)["alert"] is False
    jump = pts + [{"v": 15.0, "p": "2012", "d": "2012-01-01"}]
    assert placewatch.check_figure({"op": "move", "threshold": 5}, jump)["alert"] is True
    assert placewatch.check_figure({"op": "surprise"}, jump)["alert"] is True
    assert placewatch.check_figure({"op": "above", "threshold": 1}, [])["text"] == "No figures yet"


def test_clean_place():
    p = placewatch.clean_place({"lat": -36.8, "lon": 174.8, "km": 200, "checks": ["quakes", "nonsense"]})
    assert p["km"] == 200 and p["checks"] == ["quakes"]
    assert placewatch.clean_place({"entity": "NZL"})["checks"] == list(placewatch.DEFAULT_CHECKS)
    assert placewatch.clean_place({"lat": 0, "lon": 190})["lon"] == -170
    with pytest.raises(ValueError):
        placewatch.clean_place({})
    with pytest.raises(ValueError):
        placewatch.clean_place({"lat": 0, "lon": 0, "km": 5000})


def test_records_on_sample(home):
    db = home / "s.duckdb"
    shutil.copy(SAMPLE, db)  # its own copy: other tests hold the sample open with other settings
    q = _q(db)
    last = q("SELECT max(period_start) AS d FROM series WHERE status = 'E' AND freq = 'A'")[0]["d"]
    today = (last if isinstance(last, date) else date.fromisoformat(str(last)[:10])) + timedelta(days=366)
    rs = whatsnew.records(q, None, today)
    assert rs, "the sample holds some yearly series with a latest-year record"
    for r in rs:
        assert r["kind"] in whatsnew.RECORD_KINDS and int(r["since"]) <= int(r["date"][:4]) - 10
    seen = whatsnew.records_seen(rs, "all")
    assert all(x["seen_at"].startswith("2000") for x in seen)  # first look: nothing new
    assert not whatsnew.records(q, ["NOWHERE"], today)
    # while the last year is still going on, it is not counted
    assert all(r["date"][:4] < str(today.year - 1) for r in whatsnew.records(q, None, today - timedelta(days=300)) if r["freq"] == "A")


def test_records_that_say_the_same_thing_are_one_row():
    def r(ind, name, entity="NZL", kind="high"):
        return {"indicator_id": ind, "indicator_name": name, "entity_id": entity, "kind": kind, "freq": "A"}
    got = whatsnew.fold_same([r("pop_total", "Population"), r("pop_male", "Population, men"), r("tfr", "Fertility rate"),
                              r("pop_male", "Population, men", "AUS"), r("urban_population", "Urban population", kind="low")])
    assert [(x["indicator_id"], x["entity_id"], x["also"]) for x in got] == [
        ("pop_total", "NZL", ["Population, men"]), ("tfr", "NZL", []), ("pop_male", "AUS", []), ("urban_population", "NZL", [])]


def test_records_daily_once_a_month(home):
    t0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
    r = {"indicator_id": "x", "entity_id": "NZL", "kind": "high", "freq": "D", "period": "2026-12-01", "date": "2026-12-01"}
    whatsnew.records_seen([r], "key", t0)
    nxt = whatsnew.records_seen([{**r, "period": "2026-12-05", "date": "2026-12-05"}], "key", t0 + timedelta(days=4))
    assert nxt[0]["seen_at"].startswith("2000")  # still the same month: not new again
    jan = whatsnew.records_seen([{**r, "period": "2027-01-02", "date": "2027-01-02"}], "key", t0 + timedelta(days=32))
    assert jan[0]["seen_at"].startswith("2027-01")


def test_whatsnew_endpoints(client):
    v = client.post("/api/v1/whatsnew/visit").json()
    assert "last" in v
    w = client.get("/api/v1/whatsnew", params={"days": 30}).json()
    assert {"figures", "records", "watch", "moves", "broke", "surprises", "since"} <= set(w)
    assert client.get("/api/v1/records", params={"scope": "all"}).status_code == 200
    assert client.get("/api/v1/on-this-day").status_code == 200


def test_records_of_one_country(client):
    before = client.get("/api/v1/records", params={"scope": "all"}).json()
    r = client.get("/api/v1/records", params={"entity": "NZL"})
    assert r.status_code == 200
    rows = r.json()["items"]
    assert rows and {x["entity_id"] for x in rows} == {"NZL"}
    assert client.get("/api/v1/records", params={"scope": "all"}).json() == before  # looking marked nothing as seen


def test_watch_figure_and_place(client):
    assert client.post("/api/v1/watchlist", json={"kind": "indicator", "indicator": "pop_total", "entity": "NZL",
                                                   "op": "record"}).status_code == 200
    assert client.post("/api/v1/watchlist", json={"kind": "indicator", "indicator": "pop_total", "entity": "NZL",
                                                   "op": "sideways"}).status_code == 422
    p = client.post("/api/v1/watchlist", json={"kind": "place", "lat": -41, "lon": 174, "km": 300, "checks": ["quakes"], "name": "Wellington"})
    assert p.status_code == 200 and p.json()["km"] == 300
    items = client.get("/api/v1/watchlist").json()["items"]
    assert {x["kind"] for x in items} == {"indicator", "place"}
    assert all("text" in x for x in items)


def test_boards_and_notes(client):
    b = client.post("/api/v1/boards", json={"name": "Mine"}).json()
    c1 = client.post(f"/api/v1/boards/{b['id']}/cards", json={"kind": "figure", "indicator": "pop_total", "entity": "NZL", "title": "Pop"}).json()
    c2 = client.post(f"/api/v1/boards/{b['id']}/cards", json={"kind": "page", "title": "A page", "href": "/climate", "picture": PNG}).json()
    assert c2["picture"] is True
    assert client.get(f"/api/v1/boards/pictures/{c2['id']}.png").content.startswith(b"\x89PNG")
    assert client.post(f"/api/v1/boards/{b['id']}/cards", json={"kind": "chart"}).status_code == 422
    client.patch(f"/api/v1/boards/{b['id']}", json={"order": [c2["id"], c1["id"]]})
    got = client.get("/api/v1/boards").json()["boards"][0]
    assert [c["id"] for c in got["cards"]] == [c2["id"], c1["id"]]
    assert client.patch(f"/api/v1/boards/{b['id']}/cards/{c1['id']}", json={"size": "l"}).json()["size"] == "l"
    assert client.delete(f"/api/v1/boards/{b['id']}/cards/{c1['id']}").status_code == 200
    f = client.get("/api/v1/figure-now", params={"indicator": "pop_total", "entity": "NZL"}).json()
    assert f["name"] and f["indicator_name"] and f["value"] is not None

    n = client.post("/api/v1/notes", json={"kind": "point", "indicator": "pop_total", "entity": "NZL", "period": "2020", "text": "Covid year"}).json()
    client.post("/api/v1/notes", json={"kind": "place", "lat": -41.3, "lon": 174.8, "title": "Home port", "text": "Look here"})
    assert client.post("/api/v1/notes", json={"kind": "date", "date": "June", "text": "x"}).status_code == 422
    lst = client.get("/api/v1/notes", params={"q": "covid"}).json()
    assert [x["id"] for x in lst["items"]] == [n["id"]] and lst["names"].get("pop_total")
    geo = client.get("/api/v1/notes/places", params={"west": 170, "south": -45, "east": 178, "north": -35}).json()
    assert len(geo["features"]) == 1
    assert client.patch(f"/api/v1/notes/{n['id']}", json={"text": "Covid"}).json()["text"] == "Covid"
    assert client.delete(f"/api/v1/notes/{n['id']}").status_code == 200
    assert client.delete(f"/api/v1/boards/{b['id']}").status_code == 200
