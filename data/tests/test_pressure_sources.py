"""Pressures sources: Copernicus drought and heat (CDS API, NetCDF grids averaged over countries and farmland), the
SPEIbase fallback, WFP market prices (HDX) and Ethnic Power Relations; all with made-up files, no network."""

import json
from datetime import date
from pathlib import Path

import httpx
import numpy as np
import pytest

from worldmodel_data.connectors import pressures as PR

pytest.importorskip("h5py")


def countries(tmp: Path) -> Path:
    """Two square countries: AAA from 0 to 10 E, BBB from 10 to 20 E, both 0 to 10 N."""
    sq = lambda w, e: {"type": "Polygon", "coordinates": [[[w, 0], [e, 0], [e, 10], [w, 10], [w, 0]]]}  # noqa: E731
    fc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"ISO_A3": "AAA"}, "geometry": sq(0, 10)},
        {"type": "Feature", "properties": {"ISO_A3": "BBB"}, "geometry": sq(10, 20)}]}
    p = tmp / "countries.geojson"
    p.write_text(json.dumps(fc))
    return p


def nc(path: Path, name: str, months: int, fill) -> None:
    """A NetCDF-4 grid at 0.5 degrees over 0-20 E, 0-10 N: name(time, lat, lon) = fill(month index, lon)."""
    import h5py
    lat = np.arange(9.75, 0, -0.5)
    lon = np.arange(0.25, 20, 0.5)
    with h5py.File(path, "w") as f:
        f["latitude"] = lat
        f["longitude"] = lon
        t = f.create_dataset("valid_time", data=np.arange(months, dtype="float64"))
        t.attrs["units"] = b"months since 2020-01-01"
        a = np.zeros((months, len(lat), len(lon)), dtype="float32")
        for i in range(months):
            for j, x in enumerate(lon):
                a[i, :, j] = fill(i, x)
        a[0, 0, 0] = -9999.0
        d = f.create_dataset(name, data=a)
        d.attrs["_FillValue"] = np.float32(-9999.0)


def test_spei_grids_become_country_months(tmp_path):
    raw, scratch = tmp_path / "raw", tmp_path / "s"
    raw.mkdir(), scratch.mkdir()
    nc(raw / "spei_2020.nc", "SPEI3", 12, lambda i, x: -2.0 if x < 10 else 0.5)
    nc(raw / "spei_2020_now.nc", "SPEI3", 2, lambda i, x: -1.0 if x < 10 else 0.5)  # a newer release of Jan and Feb
    crops = np.zeros((2160, 4320))
    crops[960:1080, 2160:2220] = 5.0  # farmland only in AAA's western half
    rows = PR.spei_rows(raw, scratch, countries(tmp_path), crops, 2000, "era5_drought")
    got = {(r[1], r[2], r[3]): r[6] for r in rows.rows}
    assert got[("AAA", "pr_spei3_land", date(2020, 6, 1))] == pytest.approx(-2.0)
    assert got[("BBB", "pr_spei3_land", date(2020, 6, 1))] == pytest.approx(0.5)
    assert got[("AAA", "pr_spei3_land", date(2020, 1, 1))] == pytest.approx(-1.0)  # the newer file won
    assert got[("AAA", "pr_drought_farm_share", date(2020, 6, 1))] == 100
    assert ("BBB", "pr_spei3_farm", date(2020, 6, 1)) not in got  # no farmland there
    assert PR.accumulation("spei", "spei12_x.nc") == 12 and PR.accumulation("SPEI3", "") == 3


def test_heat_needs_a_baseline(tmp_path):
    raw, scratch = tmp_path / "raw", tmp_path / "s"
    raw.mkdir(), scratch.mkdir()
    nc(raw / "temp_2020.nc", "t2m", 12, lambda i, x: 300.0)
    assert not PR.temp_rows(raw, scratch, countries(tmp_path), 1989, "era5_drought").rows  # one year: no 1991-2020 usual


def test_plan_years_newest_first_and_skips_held():
    have = {("spei", 2024, True), ("temp", 2024, True)}
    got = PR.plan_years(have, ["spei", "temp"], 2020, date(2026, 6, 10), most=6)
    assert got[:2] == [("spei", 2026, False), ("temp", 2026, False)]
    assert ("spei", 2025, True) in got and ("spei", 2024, True) not in got
    # early in the year last year is not consolidated yet
    got = PR.plan_years(set(), ["spei"], 2020, date(2026, 2, 1))
    assert ("spei", 2025, False) in got and ("spei", 2025, True) not in got


def test_cds_retrieve_waits_for_the_job(tmp_path):
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        if req.url.host == "cds.climate.copernicus.eu":
            assert req.headers["PRIVATE-TOKEN"] == "tok"
        else:
            assert "PRIVATE-TOKEN" not in req.headers  # the key goes to the CDS only, not to the file host
        if req.method == "POST":
            assert json.loads(req.content)["inputs"]["year"] == ["2020"]
            return httpx.Response(201, json={"jobID": "j1", "status": "accepted"})
        if req.url.path.endswith("/jobs/j1"):
            return httpx.Response(200, json={"jobID": "j1", "status": "running" if calls.count(req.url.path) < 2 else "successful"})
        if req.url.path.endswith("/results"):
            return httpx.Response(200, json={"asset": {"value": {"href": "https://files.example/out.nc"}}})
        return httpx.Response(200, content=b"\x89HDF data")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    out = PR.cds_retrieve(client, "derived-drought-historical-monthly", PR.drought_inputs(2020, [1, 2], True), "tok",
                          tmp_path / "spei_2020.nc", sleep=lambda s: None)
    assert out.name == "spei_2020.nc" and out.read_bytes().startswith(b"\x89HDF")

    def refuse(req):
        return httpx.Response(403, text="required licences not accepted")
    with pytest.raises(PR.CDSError, match="licence"):
        PR.cds_retrieve(httpx.Client(transport=httpx.MockTransport(refuse)), "x", {}, "tok", tmp_path / "a.nc", sleep=lambda s: None)



def test_era5_sends_requests_moves_on_and_collects_later(tmp_path, monkeypatch):
    """A refresh puts its requests in the CDS queue, watches for cds_wait_minutes, and leaves what is still
    queued in cds_jobs.json; the next refresh collects it instead of sending it again."""
    monkeypatch.setenv("CDS_API_KEY", "tok")
    monkeypatch.setattr(PR, "_settings", lambda: {"cds_wait_minutes": 0})
    monkeypatch.setattr(PR, "plan_years", lambda have, kinds, first, today, most=8: [("spei", 2020, True), ("temp", 2020, True)])
    state = {"status": "accepted", "posts": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST":
            state["posts"] += 1
            return httpx.Response(201, json={"jobID": f"j{state['posts']}", "status": "accepted"})
        if "/jobs/" in req.url.path and req.url.path.endswith("/results"):
            return httpx.Response(200, json={"asset": {"value": {"href": "https://files.example/out.nc"}}})
        if "/jobs/" in req.url.path:
            return httpx.Response(200, json={"jobID": req.url.path.rsplit("/", 1)[1], "status": state["status"]})
        return httpx.Response(200, content=b"\x89HDF data")

    root = tmp_path / "raw" / "era5_drought"
    notes: list[str] = []
    conn = PR.ERA5Drought(httpx.Client(transport=httpx.MockTransport(handler)))
    conn.sleep = lambda s: pytest.fail("no waiting with cds_wait_minutes 0")
    conn.note = notes.append
    first = root / "2026-12" / "20261215T000000Z"
    first.mkdir(parents=True)
    (first / PR.COUNTRIES_FILE).write_text("{}")
    with pytest.raises(PR.ConnectorError, match="waiting at Copernicus"):
        conn.download(first, "2026-12")
    jobs = json.loads((root / PR.JOBS_FILE).read_text())
    assert set(jobs) == {"spei_2020.nc", "temp_2020.nc"} and state["posts"] == 2
    assert notes[-1] == "0 of 2 Copernicus requests collected, 2 still in the CDS queue"
    assert PR.ERA5Drought.more_due(first)  # due again at the next refresh, though fetched just now

    state["status"] = "successful"
    second = root / "2026-12" / "20261215T060000Z"
    second.mkdir(parents=True)
    (second / PR.COUNTRIES_FILE).write_text("{}")
    said = conn.download(second, "2026-12")
    assert state["posts"] == 2  # collected, not sent again
    assert (second / "spei_2020.nc").exists() and (second / "temp_2020.nc").exists()
    assert "spei_2020.nc" in said and json.loads((root / PR.JOBS_FILE).read_text()) == {}


def test_era5_watches_the_queue_then_moves_on(tmp_path, monkeypatch):
    monkeypatch.setenv("CDS_API_KEY", "tok")
    monkeypatch.setattr(PR, "_settings", lambda: {"cds_wait_minutes": 1})
    monkeypatch.setattr(PR, "plan_years", lambda have, kinds, first, today, most=8: [("spei", 2020, True)])
    clock = {"t": 0.0}
    monkeypatch.setattr(PR.time, "monotonic", lambda: clock["t"])

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST":
            return httpx.Response(201, json={"jobID": "j1", "status": "accepted"})
        return httpx.Response(200, json={"jobID": "j1", "status": "running"})

    raw = tmp_path / "raw" / "era5_drought" / "r" / "v"
    raw.mkdir(parents=True)
    (raw / PR.COUNTRIES_FILE).write_text("{}")
    (raw.parent / "old").mkdir()
    (raw.parent / "old" / "spei_2019.nc").write_text("x")  # something already held: no error, just nothing new
    conn = PR.ERA5Drought(httpx.Client(transport=httpx.MockTransport(handler)))
    slept: list[float] = []

    def sleep(s):
        slept.append(s)
        clock["t"] += s
    conn.sleep = sleep
    said = conn.download(raw, "r")
    assert "1 waiting in the CDS queue" in said
    assert sum(slept) <= 61 and len(slept) > 1

WFP = """date,admin1,admin2,market,latitude,longitude,category,commodity,unit,priceflag,pricetype,currency,price,usdprice
#date,#adm1+name,#adm2+name,#loc+market+name,#geo+lat,#geo+lon,#item+type,#item+name,#item+unit,#item+price+flag,#item+price+type,#currency,#value,#value+usd
2023-01-15,A,B,M1,0,0,cereals and tubers,Maize (white),KG,actual,Retail,XOF,100,0.2
2024-01-15,A,B,M1,0,0,cereals and tubers,Maize (white),KG,actual,Retail,XOF,150,0.3
2023-01-15,A,B,M1,0,0,non-food,Fuel (diesel),L,actual,Retail,XOF,500,1
2024-01-15,A,B,M1,0,0,non-food,Fuel (diesel),L,actual,Retail,XOF,450,1
2024-01-15,A,B,M1,0,0,cereals and tubers,Maize (white),KG,actual,Wholesale,XOF,999,1
"""


def test_wfp_changes():
    ch = PR.wfp_changes(WFP)
    assert ch[("staple", date(2024, 1, 1))] == [pytest.approx(50.0)]
    assert ch[("fuel", date(2024, 1, 1))] == [pytest.approx(-10.0)]


def test_epr_rows():
    text = """gwid,statename,from,to,group,groupid,gwgroupid,umbrella,size,status,reg_aut
1,Testland,2000,2001,North,1,1,,0.3,POWERLESS,false
1,Testland,2000,2001,South,2,2,,0.6,SENIOR PARTNER,false
2,Nowhere,2000,2000,X,1,1,,0.5,DISCRIMINATED,false
"""
    rows, unmatched = PR.epr_rows(text, lambda name, d: "TST" if name == "Testland" else None)
    got = {(r[2], r[3].year): r[5] for r in rows.rows}
    assert got[("pr_epr_excluded_share", 2000)] == 30.0 and got[("pr_epr_excluded_groups", 2001)] == 1.0
    assert unmatched == {"Nowhere"}


def test_a_full_cds_queue_is_not_a_failure(tmp_path, monkeypatch):
    """The CDS rejects a request when too many of one person's requests for the dataset already wait. That
    request is kept to send next time, no more are sent after it, and a request no longer wanted is cancelled."""
    monkeypatch.setenv("CDS_API_KEY", "tok")
    monkeypatch.setattr(PR, "_settings", lambda: {"cds_wait_minutes": 0})
    monkeypatch.setattr(PR, "plan_years", lambda have, kinds, first, today, most=8:
                        [("spei", 2021, True), ("spei", 2020, True), ("temp", 2020, True)])
    seen = {"posts": 0, "deleted": []}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST":
            seen["posts"] += 1
            return httpx.Response(201, json={"jobID": f"j{seen['posts']}", "status": "accepted"})
        if req.method == "DELETE":
            seen["deleted"].append(req.url.path.rsplit("/", 1)[1])
            return httpx.Response(200, json={})
        if req.url.path.endswith("/results"):
            return httpx.Response(400, json={"title": "The job has been rejected",
                                             "detail": "Maximum number queued requests for this dataset has been reached."})
        jid = req.url.path.rsplit("/", 1)[1]
        return httpx.Response(200, json={"jobID": jid, "status": "accepted" if jid == "j1" else "rejected"})

    root = tmp_path / "raw" / "era5_drought"
    root.mkdir(parents=True)
    (root / PR.JOBS_FILE).write_text(json.dumps({"spei_2015.nc": {"dataset": "x", "inputs": {}, "jobID": "old", "status": "queued"}}))
    raw = root / "2026-12" / "v"
    raw.mkdir(parents=True)
    (raw / PR.COUNTRIES_FILE).write_text("{}")
    conn = PR.ERA5Drought(httpx.Client(transport=httpx.MockTransport(handler)))
    conn.note = lambda s: None
    with pytest.raises(PR.ConnectorError, match="3 requests waiting at Copernicus"):
        conn.download(raw, "2026-12")
    assert seen["posts"] == 2  # the second was rejected for a full queue, so the third was not sent
    assert seen["deleted"] == ["old"]
    assert set(json.loads((root / PR.JOBS_FILE).read_text())) == {"spei_2021.nc"}
