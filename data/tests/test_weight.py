"""Obesity, diabetes and GLP-1 prescriptions: the WHO GHO (NCD-RisC) and NHSBSA answers made up in
the shape each API returned when checked (November 2026), and the typed-in figures, built into a
warehouse."""

import json
from datetime import date
from pathlib import Path

import duckdb
import pytest
from worldmodel_data.build import build
from worldmodel_data.config import Paths
from worldmodel_data.connectors import CONNECTORS
from worldmodel_data.connectors.weight import epd_sql, glp1_rows, ncd_rows
from worldmodel_data.vintage_store import VintageStore


def gho(code, place, kind, year, value, sex="SEX_BTSX", age="AGEGROUP_YEARS18-PLUS"):
    return {"IndicatorCode": code, "SpatialDimType": kind, "SpatialDim": place, "TimeDim": year, "Dim1": sex, "Dim2": age,
            "NumericValue": value, "Value": f"{value:.1f} [x-y]"}


BMI30 = {"value": [gho("NCD_BMI_30A", "NZL", "COUNTRY", 1980, 7.59), gho("NCD_BMI_30A", "NZL", "COUNTRY", 2024, 33.1),
                   gho("NCD_BMI_30A", "NZL", "COUNTRY", 2024, 35.0, sex="SEX_FMLE"),
                   gho("NCD_BMI_30A", "GLOBAL", "GLOBAL", 2022, 15.37), gho("NCD_BMI_30A", "AMR", "REGION", 2022, 33.3)]}
DIAB = {"value": [gho("NCD_DIABETES_PREVALENCE_AGESTD", "NZL", "COUNTRY", 2022, 8.99),
                  gho("NCD_DIABETES_PREVALENCE_AGESTD", "NZL", "COUNTRY", 2022, 11.2, age="AGEGROUP_YEARS30-PLUS")]}
CHILD = {"value": [gho("NCD_BMI_PLUS2C", "NZL", "COUNTRY", 2015, 14.1, age="AGEGROUP_YEARS05-19"),
                   gho("NCD_BMI_PLUS2C", "NZL", "COUNTRY", 2015, 9.0, age="AGEGROUP_YEARS05-09")]}


def epd(records):
    return {"help": "", "success": "true", "result": {"help": "", "success": "true", "result": {"records": records}}}


SEP25 = epd([{"code": "0601023AW", "items": 127258}, {"code": "0601023AZ", "items": 215103}, {"code": "0601023AQ", "items": 48416},
             {"code": "0601023AB", "items": 1049}])
JAN15 = epd([{"code": "0601023AB", "items": 30000}, {"code": "0601023Y0", "items": 9000}])


def test_ncd_rows():
    rows = ncd_rows({"NCD_BMI_30A": BMI30, "NCD_DIABETES_PREVALENCE_AGESTD": DIAB, "NCD_BMI_PLUS2C": CHILD})
    got = sorted((r[1], r[2], r[3].year, r[5]) for r in rows.rows)
    assert got == [("NZL", "diabetes_adult", 2022, 8.99), ("NZL", "obesity_adult", 1980, 7.59), ("NZL", "obesity_adult", 2024, 33.1),
                   ("NZL", "obesity_child", 2015, 14.1), ("world", "obesity_adult", 2022, 15.37)]


def test_glp1_rows():
    rows = glp1_rows({"202509": SEP25, "201501": JAN15, "202510": epd([])})
    got = {(r[2], r[3]): r[6] for r in rows.rows}
    assert got[("glp1_items_semaglutide_eng", date(2025, 9, 1))] == 127258
    assert got[("glp1_items_older_eng", date(2025, 9, 1))] == 48416 + 1049
    assert got[("glp1_items_eng", date(2025, 9, 1))] == 127258 + 215103 + 48416 + 1049
    assert ("glp1_items_tirzepatide_eng", date(2015, 1, 1)) not in got  # not yet prescribed: no zero before its first month
    assert not any(r[3] == date(2025, 10, 1) for r in rows.rows)  # an empty month is left out, not stored as zero
    assert {r[4] for r in rows.rows} == {"M"} and {r[1] for r in rows.rows} == {"GBR"}


def test_epd_sql():
    q = epd_sql("EPD_SNOMED_202609", "BNF_CHEMICAL_SUBSTANCE_CODE")
    assert "FROM `EPD_SNOMED_202609`" in q and "'0601023AZ'" in q and q.endswith("GROUP BY BNF_CHEMICAL_SUBSTANCE_CODE")


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("weight")
    home = Paths(tmp / "var")
    store = VintageStore(home)

    def folder(name: str, files: dict[str, object]) -> Path:
        d = tmp / name
        d.mkdir()
        for f, body in files.items():
            (d / f).write_text(json.dumps(body), encoding="utf-8")
        return d

    CONNECTORS["who_gho_ncd"]().ingest(store, folder("gho", {"NCD_BMI_30A.json": BMI30, "NCD_DIABETES_PREVALENCE_AGESTD.json": DIAB}))
    CONNECTORS["nhs_glp1"]().ingest(store, folder("nhs", {"epd_202509.json": SEP25, "epd_201501.json": JAN15}))
    cur = CONNECTORS["weight_curated"]()
    d = tmp / "curated"
    d.mkdir()
    cur.download(d, "2025")
    cur.ingest(store, d)
    return duckdb.connect(str(build(home).path), read_only=True)


def vals(con, ind, ent):
    return con.execute("SELECT period_start, value, status FROM series WHERE indicator_id = ? AND entity_id = ? ORDER BY period_start",
                       [ind, ent]).fetchall()


def test_built(con):
    assert vals(con, "obesity_adult", "NZL")[-1][:2] == (date(2024, 1, 1), 33.1)
    assert vals(con, "obesity_adult", "world") == [(date(2022, 1, 1), 15.37, "E")]
    assert vals(con, "glp1_items_tirzepatide_eng", "GBR")[-1][:2] == (date(2025, 9, 1), 215103)
    assert con.execute("SELECT frequency, domain FROM indicators WHERE indicator_id = 'glp1_items_eng'").fetchone() == ("M", "health")
    g = vals(con, "gallup_obesity_us", "USA")
    assert g[0][:2] == (date(2008, 1, 1), 25.5) and max(g, key=lambda r: r[1])[0] == date(2022, 1, 1)
    idf = vals(con, "idf_diabetes_adults", "world")
    assert idf[-1] == (date(2050, 1, 1), 853e6, "P") and idf[-2][:2] == (date(2024, 1, 1), 589e6)
    assert vals(con, "nhanes_obesity_us", "USA")[-1][:2] == (date(2022, 1, 1), 40.3)


def test_cycles_curated(tmp_path):
    store = VintageStore(Paths(tmp_path / "var"))
    cur = CONNECTORS["cycles_curated"]()
    cur.download(tmp_path, "2025")
    m, _ = cur.ingest(store, tmp_path)
    d = store.vintage_dir("cycles_curated", m.vintage)
    got = dict(duckdb.sql(f"""SELECT indicator_id || ':' || year(period_start), value FROM '{d / 'observations.parquet'}'
        WHERE source_code = 'USA'""").fetchall())
    assert got["us_overdose_deaths:2022"] == 107941 and got["nyts_vaping_hs_us:2019"] == 27.5
    assert {i["id"] for i in cur.listed_indicators} == {r.split(":")[0] for r in got}
