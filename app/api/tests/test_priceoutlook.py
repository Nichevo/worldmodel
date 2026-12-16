"""Long-term price forecasts beside the farming regions: the typed-in World Bank table, the OECD-FAO
world prices (API answer or a saved CSV), and which way the season leans against them."""

from __future__ import annotations

import os
from datetime import date

import pytest

from worldmodel_api import priceoutlook


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDMODEL_HOME", str(tmp_path))
    monkeypatch.delenv("WORLDMODEL_USER_DIR", raising=False)
    return tmp_path


# The SDMX CSV the OECD answers with labels=both: "CODE: label" in each cell.
SDMX = """STRUCTURE,STRUCTURE_ID,ACTION,REF_AREA: Reference area,FREQ: Frequency of observation,COMMODITY: Commodity,MEASURE: Measure,UNIT_MEASURE: Unit of measure,TIME_PERIOD: Time period,OBS_VALUE: Observation value
DATAFLOW,OECD.TAD.ATM:DSD_AGR@DF_OUTLOOK_2026_2035(1.1),I,WLD: World,A: Annual,CPC_0111: Wheat,XP: World price,USD_T: US dollars per tonne,2025,240
DATAFLOW,OECD.TAD.ATM:DSD_AGR@DF_OUTLOOK_2026_2035(1.1),I,WLD: World,A: Annual,CPC_0111: Wheat,XP: World price,USD_T: US dollars per tonne,2035,280
DATAFLOW,OECD.TAD.ATM:DSD_AGR@DF_OUTLOOK_2026_2035(1.1),I,WLD: World,A: Annual,CPC_0111: Wheat,XPR: World price in real terms,USD_T: US dollars per tonne,2025,240
DATAFLOW,OECD.TAD.ATM:DSD_AGR@DF_OUTLOOK_2026_2035(1.1),I,WLD: World,A: Annual,CPC_0111: Wheat,XPR: World price in real terms,USD_T: US dollars per tonne,2035,217
DATAFLOW,OECD.TAD.ATM:DSD_AGR@DF_OUTLOOK_2026_2035(1.1),I,WLD: World,A: Annual,CPC_2351: Raw sugar,XP: World price,USD_T: US dollars per tonne,2035,400
DATAFLOW,OECD.TAD.ATM:DSD_AGR@DF_OUTLOOK_2026_2035(1.1),I,WLD: World,A: Annual,CPC_22211: Butter,XP: World price,USD_T: US dollars per tonne,2030,7000
DATAFLOW,OECD.TAD.ATM:DSD_AGR@DF_OUTLOOK_2026_2035(1.1),I,AUS: Australia,A: Annual,CPC_0111: Wheat,XP: World price,USD_T: US dollars per tonne,2035,999
DATAFLOW,OECD.TAD.ATM:DSD_AGR@DF_OUTLOOK_2026_2035(1.1),I,WLD: World,A: Annual,CPC_0111: Wheat,QP: Production,T: Tonnes,2035,999
DATAFLOW,OECD.TAD.ATM:DSD_AGR@DF_OUTLOOK_2026_2035(1.1),I,WLD: World,A: Annual,CPC_0111: Wheat,XP: World price,USD_T: US dollars per tonne,1990,100
"""

# Data Explorer's own download: codes and labels in separate columns.
EXPLORER = """REF_AREA,Reference area,COMMODITY,Commodity,MEASURE,Measure,TIME_PERIOD,OBS_VALUE
WLD,World,CPC_0112,Maize,XP,World price,2034,210
WLD,World,CPC_0112,Maize,XP,World price,2025,200
"""


class Answer:
    def __init__(self, code: int, text: str = ""):
        self.status_code, self.text = code, text


def test_read_oecd_csv_world_prices_only():
    s = priceoutlook.read_oecd_csv(SDMX)
    assert s["price_wheat"]["points"] == [[2025, 240.0], [2035, 280.0]]  # 1990 dropped, Australia and production skipped
    assert s["price_wheat"]["real"] == [[2025, 240.0], [2035, 217.0]]
    assert s["price_sugar"]["points"] == [[2035, 0.4]]  # US$ per tonne -> US$ per kg like the Pink Sheet
    assert s["oecd_butter"]["name"] == "Butter"
    m = priceoutlook.read_oecd_csv(EXPLORER)
    assert m["price_maize"]["points"] == [[2025, 200.0], [2034, 210.0]]


def test_newest_flow():
    listing = "<str:Dataflow id='DSD_AGR@DF_OUTLOOK_2024_2033'/><str:Dataflow id='DSD_AGR@DF_OUTLOOK_2026_2035'/>"
    assert priceoutlook.newest_flow(listing, date(2026, 12, 1)) == "DF_OUTLOOK_2026_2035"
    assert priceoutlook.newest_flow(listing, date(2025, 1, 1)) == "DF_OUTLOOK_2024_2033"
    assert priceoutlook.newest_flow("", date(2026, 1, 1)) is None


def test_refresh_from_api_then_waits(home):
    asked = []

    def get(url, headers=None):
        asked.append(url)
        if "/dataflow/" in url:
            return Answer(200, "DSD_AGR@DF_OUTLOOK_2026_2035")
        return Answer(200, SDMX)

    d = priceoutlook.refresh(get=get, today=date(2026, 12, 16))
    assert d["edition"] == "OECD-FAO Agricultural Outlook 2026-2035" and "price_wheat" in d["series"]
    assert "DF_OUTLOOK_2026_2035,/WLD.A..." in asked[1]
    n = len(asked)
    priceoutlook.refresh(get=get, today=date(2026, 12, 20))
    assert len(asked) == n  # read about once a month
    o = priceoutlook.outlook()
    w = o["series"]["price_wheat"]["oecd"]
    assert w["base_year"] == 2025 and w["to_year"] == 2035 and w["change_pct"] == pytest.approx(16.7)
    assert w["real_per_year"] == pytest.approx(-1.0)


def test_refresh_failure_keeps_old_and_says_why(home):
    priceoutlook.refresh(get=lambda u, headers=None: Answer(200, SDMX if "/data/" in u else "DF_OUTLOOK_2026_2035"), today=date(2026, 1, 2))
    d = priceoutlook.refresh(get=lambda u, headers=None: Answer(503), today=date(2026, 3, 1))
    assert "series" in d and "503" in d["error"] and "oecd_fao_outlook" in d["error"]


def test_saved_csv_used(home):
    folder = home / "manual" / "oecd_fao_outlook"
    folder.mkdir(parents=True)
    (folder / "Agricultural Outlook 2026-2035.csv").write_text(EXPLORER, encoding="utf-8")
    d = priceoutlook.refresh(get=lambda u, headers=None: Answer(503), today=date(2026, 12, 16))
    assert d["edition"] == "OECD-FAO Agricultural Outlook 2026-2035" and "price_maize" in d["series"]


def test_world_bank_table_and_dropped_csv(home):
    wb = priceoutlook.world_bank()
    assert wb["price_wheat"]["points"][-1][2] is True and wb["price_wheat"]["points"][0][2] is False
    o = priceoutlook.outlook()
    w = o["series"]["price_wheat"]["wb"]
    assert w["from_year"] == 2025 and w["to_year"] == 2027 and w["change_pct"] > 0
    folder = home / "manual" / "price_outlook"
    folder.mkdir(parents=True)
    f = folder / "CMO April 2027.csv"
    f.write_text("price_id,year,value\nwheat,2026,300\nwheat,2028,330\n", encoding="utf-8")
    os.utime(f, (1798000000, 1798000000))  # late December 2026: years after 2025 are forecasts
    wb = priceoutlook.world_bank()
    assert wb["price_wheat"]["edition"] == "CMO April 2027"
    assert wb["price_wheat"]["points"] == [[2026, 300.0, True], [2028, 330.0, True]]
    assert wb["price_maize"]["edition"] == "CMO October 2026"  # rows not in the dropped table stay


def test_lean_and_relate(home):
    assert priceoutlook.lean(4, 0, 10) == "above"
    assert priceoutlook.lean(0, 5, 10) == "below"
    assert priceoutlook.lean(1, 1, 10) == "none"
    assert priceoutlook.lean(0, 0, 1) == "unknown"
    o = priceoutlook.outlook()
    r = priceoutlook.relate({"crop": "wheat", "name": "Wheat", "browner": 5, "greener": 1, "usual": 6}, o)
    assert r["lean"] == "above" and "above the forecast" in r["note"] and r["prices"] == ["price_wheat"]
    assert r["forecast"].startswith("World Bank (CMO October 2026): up")
    r = priceoutlook.relate({"crop": "dairy", "name": "Dairy", "browner": 0, "greener": 0, "usual": 0}, o)
    assert r["lean"] == "unknown" and r["prices"] == []  # no OECD-FAO table read yet
