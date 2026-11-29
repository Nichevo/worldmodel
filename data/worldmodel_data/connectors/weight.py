"""Body weight, diabetes and the GLP-1 drugs: the figures behind the "Weight, drugs and health"
story, also on country cards and in the indicator lists.

who_gho_ncd
    The NCD Risk Factor Collaboration's estimates, as served by the WHO Global Health
    Observatory API (keyless): adults with obesity (BMI 30 or more) and with overweight (BMI 25
    or more), age-standardised, 18 and over, since 1980; children and teenagers (5 to 19) with
    obesity; adults with diabetes, age-standardised, 18 and over, since 1990. Both sexes, every
    country and the world. Modelled estimates, so every country has every year, including
    countries with few surveys.

nhs_glp1
    NHS prescriptions of GLP-1 drugs in England, month by month: items dispensed in the
    community for semaglutide (Ozempic, Rybelsus, Wegovy), tirzepatide (Mounjaro) and the older
    ones (liraglutide, dulaglutide, exenatide, lixisenatide), from the NHS Business Services
    Authority's English Prescribing Dataset on its open data portal (keyless SQL over each
    month's table). Months already read are carried from the last vintage, so a refresh asks
    only for the last few months again (they can be revised) and any new ones. Stored on the
    United Kingdom, named as England's. Private prescriptions, which are most of those for
    weight loss, are not in it.

weight_curated
    Figures with no download, typed in from the publications named on each:
    the Gallup National Health and Well-Being Index for US adults (obesity and diabetes from
    self-reported height, weight and diagnosis, 2008 to 2025, and the share taking a GLP-1 drug
    for weight loss, 2024 and 2025); the US National Health and Nutrition Examination Survey's
    measured adult obesity, cycle by cycle since 1960 (CDC National Center for Health
    Statistics; each cycle stored on its middle year); and the number of adults (20 to 79)
    with diabetes in the world from each edition of the IDF Diabetes Atlas, with the 11th
    edition's projection for 2050 stored as a projection.
"""

from __future__ import annotations

import json
import logging
import re
import time
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote

import duckdb

from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.markets import DatedRows
from worldmodel_data.connectors.tabular import Rows, entity_for, indicator, num

log = logging.getLogger(__name__)


def _ind(id: str, name: str, description: str, unit: str, source_id: str, series: str, *, decimals: int = 1,
         bounds: tuple[float, float] = (0, 100), frequency: str = "A", agg: dict | None = None) -> dict:
    return indicator(id, name, description, unit, "health", source_id, series, decimals=decimals, default_on=True,
                     bounds=bounds, frequency=frequency, aggregation=agg or {"method": "none"})


# ------------------------------------------------------------------------------------ WHO GHO (NCD-RisC)
GHO = "https://ghoapi.azureedge.net/api/"
NCD = " NCD Risk Factor Collaboration (NCD-RisC) estimates, served by the WHO Global Health Observatory."
# GHO code -> (indicator, age group kept, name, description)
NCD_SERIES = {
    "NCD_BMI_30A": ("obesity_adult", "AGEGROUP_YEARS18-PLUS", "Adults with obesity",
                    "Share of adults (18 and over) with a body mass index of 30 or more, age-standardised so countries "
                    "with older people are not made to look heavier." + NCD),
    "NCD_BMI_25A": ("overweight_adult", "AGEGROUP_YEARS18-PLUS", "Adults with overweight or obesity",
                    "Share of adults (18 and over) with a body mass index of 25 or more, age-standardised." + NCD),
    "NCD_BMI_PLUS2C": ("obesity_child", "AGEGROUP_YEARS05-19", "Children and teenagers with obesity",
                       "Share of 5 to 19 year olds whose body mass index for their age is more than two standard "
                       "deviations above the WHO reference median." + NCD),
    "NCD_DIABETES_PREVALENCE_AGESTD": ("diabetes_adult", "AGEGROUP_YEARS18-PLUS", "Adults with diabetes",
                                       "Share of adults (18 and over) with diabetes (a high fasting blood sugar or HbA1c, "
                                       "or taking diabetes medicine), age-standardised." + NCD),
}


def ncd_rows(payloads: dict[str, dict]) -> Rows:
    """Both sexes, the age group kept for each code; countries by ISO code and the world (GLOBAL)."""
    rows = Rows()
    for code, d in payloads.items():
        if code not in NCD_SERIES:
            continue
        ind, age = NCD_SERIES[code][:2]
        for r in d.get("value") or []:
            if r.get("Dim1") not in ("SEX_BTSX", "BTSX") or (r.get("Dim2") and r.get("Dim2") != age):
                continue
            kind, place = r.get("SpatialDimType"), r.get("SpatialDim")
            ent = "world" if kind == "GLOBAL" else entity_for("iso3", place) if kind == "COUNTRY" else None
            y = num(r.get("TimeDim"))
            if ent and y:
                rows.add("iso3", ent, ind, int(y), num(r.get("NumericValue")))
    return rows


class WHOGHONcd(Connector):
    source_id = "who_gho_ncd"
    fetch_every_days = 60  # NCD-RisC publishes every year or two
    pause_seconds = 0.5

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        for i, code in enumerate(NCD_SERIES):
            if i:
                time.sleep(self.pause_seconds)
            flt = quote("Dim1 eq 'SEX_BTSX' and (SpatialDimType eq 'COUNTRY' or SpatialDimType eq 'GLOBAL')")
            self.get(f"{GHO}{code}?$filter={flt}", raw_dir / f"{code}.json", cached=False)
        return GHO

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        rows = ncd_rows({f.stem: json.loads(f.read_text(encoding="utf-8")) for f in raw_dir.glob("*.json")})
        if not len(rows):
            raise ConnectorError(f"who_gho_ncd: no values read from {raw_dir}")
        by_people = {"method": "weighted_mean", "weight": "pop_total"}  # groups: averaged by people
        self.listed_indicators = [_ind(ind, name, desc, "% of people", self.source_id, code, agg=by_people)
                                  for code, (ind, _age, name, desc) in NCD_SERIES.items()]
        return rows.stage(con, self.source_id, vintage)


# ------------------------------------------------------------------------------------ NHS England prescriptions
NHSBSA = "https://opendata.nhsbsa.net/api/3/action/"
# Monthly tables: EPD_YYYYMM (2014-01 to 2025-06, code column BNF_CHEMICAL_SUBSTANCE) and
# EPD_SNOMED_YYYYMM (2020-11 on, code column BNF_CHEMICAL_SUBSTANCE_CODE). The SNOMED one is used
# wherever it has the month.
EPD_PACKAGES = (("english-prescribing-dataset-epd-with-snomed-code", "EPD_SNOMED_", "BNF_CHEMICAL_SUBSTANCE_CODE"),
                ("english-prescribing-data-epd", "EPD_", "BNF_CHEMICAL_SUBSTANCE"))
GLP1_CODES = {  # BNF chemical substance (all in 6.1.2.3, diabetes drugs; Wegovy and Saxenda are listed there too)
    "0601023AW": "semaglutide", "0601023AZ": "tirzepatide", "0601023AB": "liraglutide",
    "0601023AQ": "dulaglutide", "0601023Y0": "exenatide", "0601023AI": "lixisenatide",
}
GLP1_FIRST = "201401"
REFETCH_MONTHS = 3  # the newest months are fetched again each time: late corrections


def epd_sql(table: str, column: str) -> str:
    codes = ", ".join(f"'{c}'" for c in GLP1_CODES)
    return f"SELECT {column} AS code, SUM(ITEMS) AS items FROM `{table}` WHERE {column} IN ({codes}) GROUP BY {column}"


def glp1_rows(months: dict[str, dict]) -> DatedRows:
    """Items by drug for each month (YYYYMM -> the API's answer): semaglutide, tirzepatide,
    the older ones together, and all of them."""
    out = DatedRows()
    months_by: dict[str, dict[str, float]] = {}
    for ym, body in months.items():
        if not re.fullmatch(r"\d{6}", ym):
            continue
        recs = ((body.get("result") or {}).get("result") or {}).get("records") or (body.get("result") or {}).get("records") or []
        by = {"semaglutide": 0.0, "tirzepatide": 0.0, "older": 0.0}
        for r in recs:
            drug = GLP1_CODES.get(str(r.get("code") or "").strip())
            v = num(r.get("items"))
            if drug and v is not None:
                by[drug if drug in by else "older"] += v
        if not recs:
            continue
        months_by[ym] = by
    started: set[str] = set()  # a drug's line starts the month it is first prescribed (no run of zeros before it)
    for ym in sorted(months_by):
        by = months_by[ym]
        day = date(int(ym[:4]), int(ym[4:]), 1)
        for k, v in by.items():
            if v > 0:
                started.add(k)
            if k in started:
                out.add("iso3", "GBR", f"glp1_items_{k}_eng", day, v, "M")
        out.add("iso3", "GBR", "glp1_items_eng", day, sum(by.values()), "M")
    return out


GLP1_NOTE = (" Prescription items dispensed in the community in England each month (NHS Business Services Authority, "
             "English Prescribing Dataset); stored on the United Kingdom. Private prescriptions, most of those for weight "
             "loss, are not counted.")


class NHSGLP1(Connector):
    source_id = "nhs_glp1"
    fetch_every_days = 30
    keeps_files = True  # months already read are carried from the last vintage
    gap = 1.0

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def _tables(self, raw_dir: Path) -> dict[str, tuple[str, str]]:
        """YYYYMM -> (table, code column), the SNOMED table where it has the month."""
        out: dict[str, tuple[str, str]] = {}
        for pkg, prefix, column in reversed(EPD_PACKAGES):  # the older dataset first, the SNOMED one overwrites
            dest = raw_dir / f"_{pkg}.json"
            self.get(f"{NHSBSA}package_show?id={pkg}", dest, cached=False)
            body = json.loads(dest.read_text(encoding="utf-8"))
            dest.unlink(missing_ok=True)
            for res in (body.get("result") or {}).get("resources") or []:
                name = str(res.get("name") or "")
                m = re.fullmatch(re.escape(prefix) + r"(\d{6})", name)
                if m and m.group(1) >= GLP1_FIRST:
                    out[m.group(1)] = (name, column)
        return out

    def download(self, raw_dir: Path, release: str) -> str:
        tables = self._tables(raw_dir)
        if not tables:
            raise ConnectorError("nhs_glp1: the NHSBSA portal listed no monthly prescribing tables")
        last = self.last_vintage_dir(raw_dir)
        have = {p.stem.split("_")[-1] for p in last.glob("epd_*.json")} if last else set()
        newest = sorted(tables)[-REFETCH_MONTHS:]
        todo = [ym for ym in sorted(tables) if ym not in have or ym in newest]
        for i, ym in enumerate(todo):
            if i:
                time.sleep(self.gap)
            table, column = tables[ym]
            url = f"{NHSBSA}datastore_search_sql?resource_id={table}&sql={quote(epd_sql(table, column))}"
            dest = raw_dir / f"epd_{ym}.json"
            try:
                self.get(url, dest, cached=False, timeout=180)
            except Exception as e:  # noqa: BLE001 - one month failing should not lose the rest
                log.warning("nhs_glp1: %s not read (%s); kept from the last vintage if there", table, e)
                dest.unlink(missing_ok=True)
                continue
            if json.loads(dest.read_text(encoding="utf-8")).get("success") in (False, "false"):
                log.warning("nhs_glp1: %s refused the query; kept from the last vintage if there", table)
                dest.unlink(missing_ok=True)
        log.info("nhs_glp1: %d months asked for, %d carried from the last vintage", len(todo), len(have - set(todo)))
        return f"{NHSBSA}datastore_search_sql"

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        rows = glp1_rows({f.stem.split("_")[-1]: json.loads(f.read_text(encoding="utf-8")) for f in raw_dir.glob("epd_*.json")})
        if not len(rows):
            raise ConnectorError(f"nhs_glp1: no prescription counts read from {raw_dir}")
        m = dict(frequency="M", bounds=(0, 1e8), decimals=0)
        self.listed_indicators = [
            _ind("glp1_items_eng", "GLP-1 drug prescriptions, England (monthly)", "All GLP-1 drugs together." + GLP1_NOTE,
                 "items", self.source_id, "all", **m),
            _ind("glp1_items_semaglutide_eng", "Semaglutide prescriptions, England (monthly)",
                 "Semaglutide: Ozempic and Wegovy injections, Rybelsus tablets." + GLP1_NOTE, "items", self.source_id, "0601023AW", **m),
            _ind("glp1_items_tirzepatide_eng", "Tirzepatide prescriptions, England (monthly)",
                 "Tirzepatide (Mounjaro)." + GLP1_NOTE, "items", self.source_id, "0601023AZ", **m),
            _ind("glp1_items_older_eng", "Older GLP-1 drug prescriptions, England (monthly)",
                 "Liraglutide (Victoza, Saxenda), dulaglutide (Trulicity), exenatide and lixisenatide." + GLP1_NOTE,
                 "items", self.source_id, "older", **m),
        ]
        return rows.stage(con, self.source_id, vintage)


# ------------------------------------------------------------------------------------ typed in
GALLUP = "https://news.gallup.com/poll/696599/obesity-rate-declining.aspx"
NHANES = "https://www.cdc.gov/nchs/products/databriefs/db508.htm"
IDF = "https://diabetesatlas.org/"
# Gallup National Health and Well-Being Index, US adults, self-reported (October 2025 release).
GALLUP_OBESITY = {2008: 25.5, 2009: 26.5, 2010: 26.6, 2011: 26.1, 2012: 26.2, 2013: 27.1, 2014: 27.7, 2015: 28.0, 2016: 28.4,
                  2017: 29.2, 2018: 31.4, 2019: 32.4, 2020: 33.4, 2021: 36.1, 2022: 39.9, 2023: 38.4, 2024: 37.5, 2025: 37.0}
GALLUP_DIABETES = {2008: 10.6, 2009: 11.0, 2010: 11.3, 2011: 10.9, 2012: 10.9, 2013: 11.1, 2014: 11.4, 2015: 11.4, 2016: 11.6,
                   2017: 11.4, 2018: 12.9, 2019: 12.5, 2020: 13.0, 2021: 12.3, 2022: 12.8, 2023: 13.6, 2024: 13.4, 2025: 13.8}
GALLUP_GLP1_WEIGHT = {2024: 5.8, 2025: 12.4}  # first quarter 2024; second and third quarters 2025
# NHANES measured obesity, adults (20 to 74 before 1999, 20 and over after; age-adjusted), on each cycle's middle year:
# 1960-62, 1971-74, 1976-80, 1988-94, 1999-2000, 2001-02, 2003-04, 2005-06, 2007-08, 2009-10, 2011-12, 2013-14, 2015-16,
# 2017-March 2020, August 2021-August 2023.
NHANES_OBESITY = {1961: 13.4, 1972: 14.5, 1978: 15.0, 1991: 22.9, 1999: 30.5, 2001: 30.5, 2003: 32.2, 2005: 34.3, 2007: 33.7,
                  2009: 35.7, 2011: 34.9, 2013: 37.7, 2015: 39.6, 2018: 41.9, 2022: 40.3}
# IDF Diabetes Atlas, adults 20 to 79 with diabetes in the world (millions), by edition year; methods changed between editions.
IDF_WORLD = {2000: 151, 2003: 194, 2006: 246, 2009: 285, 2011: 366, 2013: 382, 2015: 415, 2017: 425, 2019: 463, 2021: 537, 2024: 589}
IDF_WORLD_2050 = 853


def curated_rows() -> Rows:
    rows = Rows()
    for ind, figures in (("gallup_obesity_us", GALLUP_OBESITY), ("gallup_diabetes_us", GALLUP_DIABETES),
                         ("gallup_glp1_weight_us", GALLUP_GLP1_WEIGHT), ("nhanes_obesity_us", NHANES_OBESITY)):
        for y, v in figures.items():
            rows.add("iso3", "USA", ind, y, v)
    for y, v in IDF_WORLD.items():
        rows.add("iso3", "world", "idf_diabetes_adults", y, v * 1e6)
    rows.add("iso3", "world", "idf_diabetes_adults", 2050, IDF_WORLD_2050 * 1e6, status="P")
    return rows


class WeightCurated(Connector):
    source_id = "weight_curated"
    frozen = True
    fetch_version = 1  # raise when the typed-in figures change, so a refresh stores them again

    def default_release(self, fetched_at: datetime) -> str:
        return "2025"

    def release_from_files(self, files: list[Path]) -> str | None:
        return "2025"

    def download(self, raw_dir: Path, release: str) -> str:
        r = curated_rows()
        (raw_dir / "weight_curated.json").write_text(json.dumps([list(x[:4]) + [x[5], x[6]] for x in r.rows], default=str),
                                                     encoding="utf-8")
        return "figures typed in from Gallup, CDC NHANES and the IDF Diabetes Atlas (connectors/weight.py)"

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        p = raw_dir / "weight_curated.json"
        rows = Rows()
        if p.exists():
            for scheme, code, ind, day, v, status in json.loads(p.read_text(encoding="utf-8")):
                rows.add(scheme, code, ind, int(str(day)[:4]), v, status=status)
        else:
            rows = curated_rows()
        g = " Gallup National Health and Well-Being Index (self-reported height and weight, so lower than measured surveys)."
        self.listed_indicators = [
            _ind("gallup_obesity_us", "US adults with obesity (Gallup survey)", "Share of US adults with a body mass index of "
                 "30 or more, from the height and weight they report." + g, "% of people", self.source_id, "gallup:obesity"),
            _ind("gallup_diabetes_us", "US adults with diabetes (Gallup survey)", "Share of US adults who say they have "
                 "been diagnosed with diabetes." + g, "% of people", self.source_id, "gallup:diabetes"),
            _ind("gallup_glp1_weight_us", "US adults taking a GLP-1 drug for weight loss (Gallup survey)", "Share of US "
                 "adults who say they take a GLP-1 drug (such as Ozempic, Wegovy, Mounjaro or Zepbound) to lose weight; "
                 "first asked in 2024." + g, "% of people", self.source_id, "gallup:glp1"),
            _ind("nhanes_obesity_us", "US adults with obesity (measured, NHANES)", "Share of US adults with a body mass "
                 "index of 30 or more, measured by the National Health and Nutrition Examination Survey (CDC); each survey "
                 "cycle is shown on its middle year (2017 to March 2020 on 2018, August 2021 to August 2023 on 2022). Adults "
                 "20 to 74 before 1999, 20 and over after, age-adjusted.", "% of people", self.source_id, "nhanes:obesity"),
            _ind("idf_diabetes_adults", "Adults with diabetes in the world (IDF Diabetes Atlas)", "Adults aged 20 to 79 "
                 "with diabetes, from each edition of the International Diabetes Federation's Diabetes Atlas (methods changed "
                 "between editions); 2050 is the 11th edition's projection.", "people", self.source_id, "idf:world",
                 decimals=0, bounds=(0, 2e9)),
        ]
        return rows.stage(con, self.source_id, vintage)
