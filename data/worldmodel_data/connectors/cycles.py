"""Figures behind the cycle stories (smoking, teenagers and phones, opioids, lead and crime) that
no download gives, typed in from the publications named on each indicator.

cycles_curated
    US drug overdose deaths, all drugs, a year (CDC National Center for Health Statistics; 2024
    provisional). US high school students who used e-cigarettes or smoked cigarettes in the last
    30 days (CDC/FDA National Youth Tobacco Survey; taken online from 2021, so later years are not
    strictly comparable). US 12 to 17 year olds with a major depressive episode in the last year
    (SAMHSA National Survey on Drug Use and Health; 2020 left out because of a change of method).
    US teenagers (13 to 17) who say they are online almost constantly (Pew Research Center; the
    2014-15 survey stored on 2015). Children's blood lead in the US (geometric mean for ages 1 to
    5, CDC NHANES, each survey stored on its middle year). US violent crimes per 100,000 people
    (FBI Uniform Crime Reports, as published).
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import duckdb

from worldmodel_data.connectors.base import Connector
from worldmodel_data.connectors.tabular import Rows, indicator

US_OVERDOSE_DEATHS = {1999: 16849, 2005: 29813, 2010: 38329, 2015: 52404, 2016: 63632, 2017: 70237, 2018: 67367,
                      2019: 70630, 2020: 91799, 2021: 106699, 2022: 107941, 2023: 105007, 2024: 80391}
NYTS_VAPING_HS = {2011: 1.5, 2014: 13.4, 2015: 16.0, 2017: 11.7, 2018: 20.8, 2019: 27.5, 2020: 19.6, 2021: 11.3,
                  2022: 14.1, 2023: 10.0, 2024: 7.8}
NYTS_SMOKING_HS = {2011: 15.8, 2015: 9.3, 2019: 5.8, 2023: 1.9}
NSDUH_TEEN_DEPRESSION = {2005: 8.8, 2010: 8.0, 2012: 9.1, 2014: 11.4, 2015: 12.5, 2016: 12.8, 2017: 13.3, 2018: 14.4,
                         2019: 15.7, 2021: 20.1, 2022: 19.5, 2023: 18.1}
PEW_TEENS_ONLINE_CONSTANTLY = {2015: 24, 2022: 46, 2024: 46}
CHILD_BLOOD_LEAD_US = {1978: 15.0, 1990: 3.6, 2000: 2.2, 2008: 1.5, 2016: 0.8}
US_VIOLENT_CRIME = {1960: 160.9, 1965: 200.2, 1970: 363.5, 1975: 487.8, 1980: 596.6, 1985: 558.1, 1990: 731.8,
                    1991: 758.2, 1995: 684.5, 2000: 506.5, 2005: 469.0, 2010: 404.5, 2014: 361.6, 2019: 380.8,
                    2020: 398.5, 2022: 380.7, 2023: 363.8}

FIGURES = (  # indicator, series code, figures
    ("us_overdose_deaths", "cdc:overdose", US_OVERDOSE_DEATHS),
    ("nyts_vaping_hs_us", "nyts:vaping", NYTS_VAPING_HS),
    ("nyts_smoking_hs_us", "nyts:smoking", NYTS_SMOKING_HS),
    ("nsduh_teen_depression_us", "nsduh:mde", NSDUH_TEEN_DEPRESSION),
    ("pew_teens_online_constantly_us", "pew:online", PEW_TEENS_ONLINE_CONSTANTLY),
    ("child_blood_lead_us", "nhanes:lead", CHILD_BLOOD_LEAD_US),
    ("us_violent_crime_rate", "fbi:violent", US_VIOLENT_CRIME),
)


def curated_rows() -> Rows:
    rows = Rows()
    for ind, _, figures in FIGURES:
        for y, v in figures.items():
            rows.add("iso3", "USA", ind, y, v)
    return rows


def _ind(id: str, name: str, description: str, unit: str, series: str, *, decimals: int = 1,
         bounds: tuple[float, float] = (0, 100)) -> dict:
    return indicator(id, name, description, unit, "health", "cycles_curated", series, decimals=decimals, default_on=True,
                     bounds=bounds, aggregation={"method": "none"})


class CyclesCurated(Connector):
    source_id = "cycles_curated"
    frozen = True
    fetch_version = 1  # raise when the typed-in figures change, so a refresh stores them again

    def default_release(self, fetched_at: datetime) -> str:
        return "2025"

    def release_from_files(self, files: list[Path]) -> str | None:
        return "2025"

    def download(self, raw_dir: Path, release: str) -> str:
        r = curated_rows()
        (raw_dir / "cycles_curated.json").write_text(json.dumps([list(x[:4]) + [x[5], x[6]] for x in r.rows], default=str),
                                                     encoding="utf-8")
        return "figures typed in from the CDC, SAMHSA, Pew Research Center and the FBI (connectors/cycles.py)"

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        p = raw_dir / "cycles_curated.json"
        rows = Rows()
        if p.exists():
            for scheme, code, ind, day, v, status in json.loads(p.read_text(encoding="utf-8")):
                rows.add(scheme, code, ind, int(str(day)[:4]), v, status=status)
        else:
            rows = curated_rows()
        s = {ind: series for ind, series, _ in FIGURES}
        self.listed_indicators = [
            _ind("us_overdose_deaths", "US drug overdose deaths", "Deaths from drug overdoses in the United States a year, "
                 "all drugs, from death certificates (CDC National Center for Health Statistics); 2024 is provisional.",
                 "deaths", s["us_overdose_deaths"], decimals=0, bounds=(0, 1e6)),
            _ind("nyts_vaping_hs_us", "US high school students who vape", "Share of US high school students who used an "
                 "e-cigarette in the last 30 days (National Youth Tobacco Survey, CDC and FDA). Taken online from 2021, "
                 "so later years are not strictly comparable with earlier ones.", "% of people", s["nyts_vaping_hs_us"]),
            _ind("nyts_smoking_hs_us", "US high school students who smoke", "Share of US high school students who smoked "
                 "a cigarette in the last 30 days (National Youth Tobacco Survey, CDC and FDA).", "% of people",
                 s["nyts_smoking_hs_us"]),
            _ind("nsduh_teen_depression_us", "US teenagers with major depression", "Share of US 12 to 17 year olds who had "
                 "a major depressive episode in the last year (SAMHSA National Survey on Drug Use and Health). 2020 is "
                 "left out: the survey changed how it was done that year.", "% of people", s["nsduh_teen_depression_us"]),
            _ind("pew_teens_online_constantly_us", "US teenagers online almost constantly", "Share of US 13 to 17 year "
                 "olds who say they use the internet almost constantly (Pew Research Center; the 2014-15 survey on 2015).",
                 "% of people", s["pew_teens_online_constantly_us"], decimals=0),
            _ind("child_blood_lead_us", "Lead in US children's blood", "Geometric mean blood lead of US children aged 1 to "
                 "5, micrograms per decilitre (CDC NHANES; each survey on its middle year: 1976-80 on 1978, 1988-91 on "
                 "1990, 2015-16 on 2016).", "µg/dL", s["child_blood_lead_us"], decimals=1, bounds=(0, 50)),
            _ind("us_violent_crime_rate", "US violent crime rate (FBI)", "Violent crimes (murder, rape, robbery and "
                 "aggravated assault) reported to police per 100,000 people in the United States, as published in the "
                 "FBI's Uniform Crime Reports; later revisions differ slightly.", "per 100,000 people",
                 s["us_violent_crime_rate"], bounds=(0, 5000)),
        ]
        return rows.stage(con, self.source_id, vintage)
