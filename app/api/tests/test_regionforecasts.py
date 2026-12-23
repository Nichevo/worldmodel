"""Forecasts beside the farming regions: weather ahead (Open-Meteo 16 days + seasonal), greenness ahead,
USDA production forecasts, years layered, and seasons north and south."""

from __future__ import annotations

import io
import zipfile
from datetime import date, timedelta

import pytest

from worldmodel_api import regionwatch, usdapsd


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    return tmp_path


class Answer:
    def __init__(self, code: int, body=None, content: bytes = b""):
        self.status_code, self._body, self.content = code, body, content

    def json(self):
        return self._body


def _days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def test_weather_ahead_from_forecast_and_seasonal(home):
    today = date.today()
    normal_days = _days(date(1991, 1, 1), date(2020, 12, 31))

    def get(url, params=None):
        if url == regionwatch.ARCHIVE:
            return Answer(200, {"daily": {"time": [d.isoformat() for d in normal_days], "temperature_2m_mean": [15.0] * len(normal_days)}})
        if url == regionwatch.FORECAST:
            ds = _days(today, today + timedelta(days=15))
            return Answer(200, {"daily": {"time": [d.isoformat() for d in ds], "precipitation_sum": [0.5] * 16, "temperature_2m_mean": [17.0] * 16}})
        if url == regionwatch.SEASONAL:
            if "anomaly" in params["monthly"]:
                return Answer(400, {"error": True})  # the names are not known: tried again without
            ms = [(today.replace(day=1) + timedelta(days=32 * k)).strftime("%Y-%m") for k in range(4)]
            return Answer(200, {"monthly": {"time": ms, "precipitation_mean_ecmwf_seas5_ensemble_mean": [30, 30, 90, 90],
                                            "temperature_2m_mean_ecmwf_seas5_ensemble_mean": [16, 16, 16, 16]}})
        raise AssertionError(url)

    f = regionwatch._weather_file("canterbury")
    f.write_text('{"normal": {"start": "1991-01-01", "rain": [' + ",".join(["2.0"] * len(normal_days)) + "]}}", encoding="utf-8")
    regionwatch.outlook_refresh("canterbury", get=get)
    w = regionwatch.weather_ahead("canterbury", today=today)
    assert w["next"]["rain_mm"] == 8 and w["next"]["usual_mm"] == 32 and w["next"]["rain_pct"] == 25
    assert w["next"]["temp_diff"] == 2.0
    assert w["months"][0]["rain_pct"] < 60 and w["months"][0]["temp_diff"] == 1.0 and not w["months"][0]["own_normal"]
    assert "much drier than usual" in w["words"]


def test_seasonal_months_prefers_own_anomalies():
    m = regionwatch._seasonal_months({"time": ["2027-01"], "precipitation_sum": [50], "precipitation_anomaly": [-25], "temperature_2m_anomaly": [0.8]})
    assert m == [{"month": "2027-01", "rain": 50, "temp": None, "rain_anom": -25, "temp_anom": 0.8}]


def test_greenness_ahead_gap_halves():
    today = date(2026, 12, 17)
    a = regionwatch.greenness_ahead([{"day": "2027-01-16", "low": 0.4, "high": 0.6}], -0.2, today)
    assert a[0]["guess"] == pytest.approx(0.5 - 0.1, abs=0.01)  # 30 days on: half the gap
    assert regionwatch.greenness_ahead([{"day": "2027-01-16", "low": 0.4, "high": 0.6}], None, today)[0]["guess"] is None


def test_season_north_south_tropics():
    line = [{"day": (date(2026, 1, 5) + timedelta(days=10 * k)).isoformat(), "low": 0.2, "high": 0.8 if k in (16, 17, 18, 19, 20) else 0.3} for k in range(36)]
    s = regionwatch.season(regionwatch.region("us_corn_belt"), line, date(2026, 12, 17))
    assert s["hemisphere"] == "north" and s["now"] == "Winter" and s["greenest"] == "Jun-Jul"
    assert regionwatch.season(regionwatch.region("canterbury"), None, date(2026, 12, 17))["now"] == "Summer"
    assert regionwatch.season(regionwatch.region("mekong_delta"), None, date(2026, 12, 17))["hemisphere"] == "tropics"


def _psd_zip(rows: list[tuple]) -> bytes:
    head = "Commodity_Code,Commodity_Description,Country_Code,Country_Name,Market_Year,Calendar_Year,Month,Attribute_ID,Attribute_Description,Unit_ID,Unit_Description,Value\n"
    body = "".join(f'0410000,"{c}",{cc},"{n}",{y},2026,12,28,{a},8,(1000 MT),{v}\n' for c, cc, n, y, a, v in rows)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("psd_grains_pulses.csv", head + body)
    return buf.getvalue()


def test_usda_read_and_forecast(home):
    rows = [("Wheat", "US", "United States", y, "Production", v) for y, v in ((2020, 50000), (2021, 45000), (2022, 45000), (2023, 50000), (2024, 54000), (2025, 50000), (2026, 55000))]
    rows += [("Wheat", "E4", "European Union", 2026, "Production", 130000), ("Wheat", "E4", "European Union", 2025, "Production", 120000)]
    rows += [("Wheat", "US", "United States", 2026, "Yield", 3.2), ("Barley", "XX", "Atlantis", 2026, "Production", 1), ("Corn", "US", "United States", 2026, "Ending Stocks", 9)]
    raw = _psd_zip(rows)

    def get(url):
        return Answer(200, content=raw) if url.endswith("psd_grains_pulses_csv.zip") else Answer(404)

    d = usdapsd.refresh(get=get, force=True)
    assert d["release"] == "2026-12" and "psd_oilseeds_csv.zip" in d["error"]
    f = usdapsd.forecast("wheat", "USA")
    assert f["year"] == 2026 and f["production"] == 55000 and f["vs_last_pct"] == 10.0 and f["vs_5yr_pct"] == pytest.approx(12.7, abs=0.1)
    assert f["yield"] == 3.2
    fr = usdapsd.forecast("wheat", "FRA")
    assert fr["where"] == "EU" and fr["vs_last_pct"] == pytest.approx(8.3, abs=0.1)
    assert usdapsd.world("wheat")["production"] == 185000
    assert usdapsd.forecast("maize", "USA") is None  # stocks are not kept


def test_usda_oil_crops_and_old_eu_members(home):
    """Checked against the live PSD files 2026-12-17: Ukraine's oil crop is sunflower (13 Mt), not rapeseed (4.4 Mt);
    Córdoba grows peanuts; old Spanish rows (before the EU figure) must not hide the EU's olive oil."""
    rows = [("Oilseed, Rapeseed", "UP", "Ukraine", y, "Production", 4350) for y in (2025, 2026)]
    rows += [("Oilseed, Sunflowerseed", "UP", "Ukraine", y, "Production", v) for y, v in ((2025, 10700), (2026, 13000))]
    rows += [("Oilseed, Rapeseed", "AR", "Argentina", 2026, "Production", 50), ("Oilseed, Peanut", "AR", "Argentina", 2026, "Production", 1525)]
    rows += [("Oilseed, Rapeseed", "SP", "Spain", 1990, "Production", 10), ("Oil, Olive", "SP", "Spain", 1990, "Production", 600)]
    rows += [("Oil, Olive", "E4", "European Union", y, "Production", v) for y, v in ((2025, 2043), (2026, 2100))]
    rows += [("Oilseed, Rapeseed", "E4", "European Union", 2026, "Production", 19000)]
    keep = usdapsd._trim(usdapsd.read_zip(_psd_zip(rows), {}, {"ukraine": "UKR", "argentina": "ARG", "spain": "ESP"}))
    assert usdapsd.forecast("veg_oils", "UKR", keep)["commodity"] == "Oilseed, Sunflowerseed"
    assert usdapsd.forecast("veg_oils", "ARG", keep, region="cordoba_ar")["commodity"] == "Oilseed, Peanut"
    olive = usdapsd.forecast("veg_oils", "ESP", keep, region="andalusia")
    assert olive["commodity"] == "Oil, Olive" and olive["where"] == "EU" and olive["production"] == 2100
    w = usdapsd.world("veg_oils", keep)
    assert w["commodity"].startswith("Oilseeds") and w["production"] == 4350 + 13000 + 50 + 1525 + 19000


def test_usda_saved_zip_when_site_fails(home):
    folder = home / "manual" / "usda_psd"
    folder.mkdir(parents=True)
    (folder / "psd_grains_pulses_csv.zip").write_bytes(_psd_zip([("Corn", "BR", "Brazil", 2026, "Production", 130000)]))
    d = usdapsd.refresh(get=lambda url: Answer(503), force=True)
    assert usdapsd.forecast("maize", "BRA", d)["production"] == 130000


def test_years_layered(home):
    fid = "f1"
    regionwatch._save_samples({"canterbury": {"fields": [{"id": fid}]}})
    rows = {}
    for yr in (2024, 2025, 2026):
        for k in range(0, 360, 20):
            d = (date(yr, 1, 1) + timedelta(days=k)).isoformat()
            rows[d] = {"day": d, "ndvi": 0.5 + (yr - 2025) * 0.05}
    # north of the equator: calendar years
    regionwatch._save_samples({"us_corn_belt": {"fields": [{"id": fid}]}, "canterbury": {"fields": [{"id": fid}]}})
    out = regionwatch.years_layered("us_corn_belt", readings_of=lambda f: {"rows": rows})
    assert [y["year"] for y in out] == [2026, 2025, 2024]
    assert out[0]["points"][0]["day"] == "01-06" and out[0]["points"][0]["ndvi"] == pytest.approx(0.55)
    # south of it: July to June, so a summer season is not cut at the new year
    out = regionwatch.years_layered("canterbury", readings_of=lambda f: {"rows": rows})
    assert [y["label"] for y in out] == ["2026-27", "2025-26", "2024-25", "2023-24"]
    last = next(y for y in out if y["year"] == 2025)
    assert last["points"][0]["x"].startswith("2001-07") and last["points"][-1]["x"] >= "2002-06-01"
    assert sorted({round(p["ndvi"], 3) for p in last["points"]}) == [0.5, 0.55]


def test_guess_check_needs_its_own_past(home):
    fid = "g1"
    regionwatch._save_samples({"canterbury": {"fields": [{"id": f"{fid}{i}"} for i in range(3)]}})
    rows = {}
    for i in range(0, 3 * 365, 5):
        d = date(2024, 1, 1) + timedelta(days=i)
        import math
        rows[d.isoformat()] = {"day": d.isoformat(), "ndvi": 0.6 + 0.2 * math.sin(d.timetuple().tm_yday / 365 * 6.283) + (0.1 if d.year == 2025 else 0)}
    g = regionwatch.guess_check("canterbury", readings_of=lambda f: {"rows": rows})
    assert g and g["cases"] > 20 and g["better_pct"] is not None and isinstance(g["show"], bool)
    assert regionwatch.guess_check("nowhere_yet", readings_of=lambda f: {"rows": {}}) is None


def test_seasonal_months_live_names():
    m = regionwatch._seasonal_months({"time": ["2026-12-01"], "temperature_2m_mean": [16.2], "precipitation_mean": [79.5],
                                      "temperature_2m_anomaly": [1.0], "precipitation_anomaly": [3.7]})
    assert m[0]["rain"] == 79.5 and m[0]["rain_anom"] == 3.7 and m[0]["temp_anom"] == 1.0


def test_rounds_fill_in_by_day_while_fields_wait_for_a_first_reading(monkeypatch):
    monkeypatch.setattr(regionwatch, "backlog", lambda: {"fields": 40, "unread": 5, "share": 0.125})
    assert regionwatch.filling_in({})
    assert not regionwatch.filling_in({"region_fill_daytime": False})
    monkeypatch.setattr(regionwatch, "backlog", lambda: {"fields": 40, "unread": 0, "share": 0.0})
    assert not regionwatch.filling_in({})
