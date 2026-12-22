"""More economic figures, to fill the gaps a full economics site has (wages, money, credit, prices
by kind, national accounts by industry, households, business, taxes, governance, credit ratings).

oecd_econ
    OECD Data Explorer SDMX API (sdmx.oecd.org), keyless, CSV with labels, one file per table:
    DF_PRICES_ALL      consumer prices by kind (all items, food, energy, housing, core) and the EU's
                       harmonised index, monthly (quarterly for New Zealand and Australia)
    DF_FINMARK         the overnight (call money) interbank rate
    DF_MONAGG          money supply, M1 and M3
    DF_INDSERV         production of manufacturing, mining, utilities and construction, housing
                       starts, new car registrations (count)
    DF_BTS             capacity utilisation in manufacturing (business surveys)
    DF_IALFS_INDIC     employed and unemployed persons, employment and participation rates,
                       long-term and youth unemployment
    DF_HHDASH_INDIC    households: saving rate, real disposable income and spending per person,
                       labour underutilisation
    DF_PDB_ULC_Q       unit labour costs, pay per employee and output per person employed
    DF_TIE             business bankruptcies and new businesses
    DF_QNA             quarterly national accounts: GDP on a year ago, investment, household
                       spending, inventories and output by industry
    AV_AN_WAGE         average annual wages (yearly)
    DF_CIT             corporate income tax rate (combined, yearly)
    The OECD limits how many tables an address may ask for in an hour, so the tables are fetched
    a few seconds apart and one refused table keeps its last copy.

bis_more
    BIS statistics API: central bank total assets (WS_CBTA, monthly, US dollars and local
    currency) and credit to the private non-financial sector (WS_TC, quarterly, % of GDP).

eurostat_labour
    Eurostat SDMX API, SDMX-CSV: the job vacancy rate (jvs_q_r21, quarterly, NACE Rev. 2.1; the table
    before it, jvs_q_nace2, stopped at the end of 2025) and the home
    ownership rate (ilc_lvho02, yearly), EU and neighbouring countries.

eurostat_hicp
    Eurostat SDMX API, SDMX-CSV: monthly harmonised consumer prices (prc_hicp_minr, ECOICOP ver. 2
    from 2026), on a year ago and on the month before, all items, core, food, energy and housing,
    for each EU and EEA country, the EU and the euro area. Fills the gap the OECD left from
    January 2026. Also producer prices in industry on a year ago (sts_inpp_m), which the OECD
    stopped publishing in early 2023.

statsnz_consents
    Stats NZ "Building consents issued" monthly release, the Excel tables (about 200 KB): new homes
    consented each month, and against a year before. The OECD's figure for New Zealand stops in April 2026.

fred_us
    FRED (the FRED API with FRED_API_KEY, else fredgraph.csv), United States: payrolls, jobless claims, job openings, housing
    starts and permits, factory orders, capacity use, corporate profits, consumer credit, saving,
    disposable income, spending, producer prices, inflation expectations, the Fed's balance sheet, M2, petrol
    prices; and Bitcoin and Ether prices (Coinbase, daily).

wb_wgi
    World Bank Worldwide Governance Indicators (World Bank API source 3), yearly, about 200
    countries: control of corruption, government effectiveness, political stability, regulatory
    quality, rule of law, voice and accountability (estimate, about -2.5 to 2.5).

tax_foundation
    Tax Foundation's corporate tax rates around the world, 1980 onwards (CSV on GitHub).

credit_ratings
    Wikipedia's "List of countries by credit rating" (one page, read once a month): S&P, Moody's
    and Fitch long-term foreign-currency ratings and outlooks, kept as a score (AAA = 22, D = 1).

ti_cpi
    Transparency International Corruption Perceptions Index: the yearly results file, saved by hand
    (score 0-100 and rank).

ilostat_quarterly
    ILOSTAT bulk files (as ilostat_earnings): quarterly employed and unemployed persons, the
    unemployment rate, labour force participation and the employment-to-population ratio, for
    about 100 countries the OECD does not cover.

mbie_fuel
    MBIE weekly fuel price monitoring (New Zealand): regular petrol, premium petrol and diesel
    retail prices, cents a litre.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path

import duckdb

from worldmodel_data.connectors import fred
from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.econ_monthly import _area, _find, figure, period_start, yoy
from worldmodel_data.connectors.housing import code, read_csv
from worldmodel_data.connectors.markets import DatedRows, parse_day
from worldmodel_data.connectors.tabular import entity_for, indicator, key, num, xlsx_rows, xlsx_sheet_names

log = logging.getLogger(__name__)

OECD = "https://sdmx.oecd.org/public/rest/data/"
OECD_PAUSE = 4.0  # seconds between OECD tables (the API limits requests an hour)


# ------------------------------------------------------------------------------- figures
@dataclass(frozen=True)
class Fig:
    id: str
    name: str
    desc: str
    unit: str
    decimals: int = 1
    bounds: tuple[float, float] = (-1e15, 1e15)
    freq: str = "M"  # M (monthly or quarterly), A, W, D
    domain: str = "economy"
    on: bool = False  # switched on in the menus


F = [
    # prices
    Fig("m_cpi_index", "Consumer price index", "All items, the country's own base year = 100.", "index", 1, (0, 1e9)),
    Fig("m_cpi_mom", "Inflation on the month before", "Consumer prices against the month (quarter) before.", "%", 1, (-50, 1000)),
    Fig("m_core_cpi_yoy", "Core inflation (excluding food and energy)", "Consumer prices excluding food and energy, against a "
        "year before: the underlying trend.", "%", 1, (-50, 50000), on=True),
    Fig("m_food_cpi_yoy", "Food inflation", "Prices of food and non-alcoholic drinks against a year before.", "%", 1, (-60, 50000)),
    Fig("m_energy_cpi_yoy", "Energy prices on a year ago", "Household energy and motor fuel prices against a year before.",
        "%", 1, (-90, 50000)),
    Fig("m_housing_cpi_yoy", "Housing and utilities prices on a year ago", "Rents, upkeep, water, power and fuels against a "
        "year before.", "%", 1, (-60, 50000)),
    Fig("m_hicp_yoy", "Harmonised inflation (HICP)", "The EU's harmonised index of consumer prices against a year before.",
        "%", 1, (-50, 50000)),
    Fig("m_hicp_mom", "Harmonised inflation on the month before (HICP)", "The EU's harmonised index against the month before.",
        "%", 1, (-50, 1000)),
    Fig("m_ppi_mom", "Producer prices on the month before", "Producer prices against the month before.", "%", 1, (-50, 1000)),
    # money and credit
    Fig("m_rate_interbank", "Overnight interbank rate", "The call money (overnight) rate between banks, monthly average.",
        "%", 2, (-10, 1000)),
    Fig("m_m1", "Money supply M1", "Notes, coins and overnight deposits, local currency, end of month.", "local currency", 0, (0, 1e17)),
    Fig("m_m3", "Money supply M3 (broad money)", "M1 plus savings and short-term deposits and money market funds, local "
        "currency.", "local currency", 0, (0, 1e17)),
    Fig("m_m1_yoy", "Money supply M1 on a year ago", "Growth of M1 against a year before.", "%", 1, (-90, 10000)),
    Fig("m_m3_yoy", "Money supply M3 on a year ago", "Growth of broad money against a year before.", "%", 1, (-90, 10000), on=True),
    Fig("cb_assets_usd", "Central bank balance sheet (US dollars)", "The central bank's total assets, US dollars at market "
        "exchange rates, end of month. BIS.", "US$", 0, (0, 1e15)),
    Fig("cb_assets_lcu", "Central bank balance sheet (local currency)", "The central bank's total assets, local currency, "
        "end of month. BIS.", "local currency", 0, (0, 1e18)),
    Fig("m_private_credit_gdp", "Private sector debt (% of GDP), quarterly", "Credit to households and firms (the private "
        "non-financial sector) from all lenders, % of GDP, adjusted for breaks. BIS.", "% of GDP", 1, (0, 2000), on=True),
    # production and business
    Fig("m_manuf_yoy", "Manufacturing production on a year ago", "Factory output volume against a year before.", "%", 1, (-90, 500)),
    Fig("m_mining_yoy", "Mining production on a year ago", "Mines and quarries output volume against a year before.", "%", 1, (-95, 1000)),
    Fig("m_utilities_yoy", "Electricity and gas output on a year ago", "Output of power, gas and steam suppliers against a year before.",
        "%", 1, (-90, 500)),
    Fig("m_construction_yoy", "Construction output on a year ago", "Building and civil engineering work done (volume) against a "
        "year before.", "%", 1, (-95, 1000)),
    Fig("m_ip_mom", "Industrial production on the month before", "Industry output volume against the month before, seasonally "
        "adjusted.", "%", 1, (-60, 200)),
    Fig("m_starts_yoy", "Housing starts on a year ago", "Dwellings whose building started, against a year before.", "%", 1, (-99, 5000)),
    Fig("m_car_regs_count", "New car registrations", "New passenger cars registered in the month.", "cars", 0, (0, 1e8)),
    Fig("m_capacity_util", "Capacity utilisation (manufacturing)", "How much of factories' capacity is in use, from business "
        "surveys.", "%", 1, (0, 100)),
    Fig("m_bankruptcies", "Business bankruptcies", "Firms declared bankrupt in the period.", "firms", 0, (0, 1e7)),
    Fig("m_bankruptcies_yoy", "Business bankruptcies on a year ago", "Bankruptcies against the same period a year before.",
        "%", 1, (-100, 10000)),
    Fig("m_business_entries", "New businesses", "Firms registered (entries) in the period.", "firms", 0, (0, 1e8)),
    # labour
    Fig("m_employed", "Employed persons", "People in work, aged 15 and over (or the nearest range the country reports).",
        "persons", 0, (0, 2e9), on=True),
    Fig("m_employment_change", "Employment change", "Change in the number of people in work from the period before.",
        "persons", 0, (-1e9, 1e9)),
    Fig("m_unemployed", "Unemployed persons", "People out of work and looking for it.", "persons", 0, (0, 5e8)),
    Fig("m_emp_rate", "Employment rate (15-64)", "Share of people aged 15 to 64 in work.", "%", 1, (0, 100)),
    Fig("m_participation", "Labour force participation (15-64)", "Share of people aged 15 to 64 working or looking for work.",
        "%", 1, (0, 100), on=True),
    Fig("m_lt_unemployment", "Long-term unemployment rate", "People unemployed for a year or more, as a share of the labour force.",
        "%", 1, (0, 60)),
    Fig("m_youth_unemployment", "Youth unemployment rate (15-24), monthly", "Share of the labour force aged 15 to 24 out of work.",
        "%", 1, (0, 100), on=True),
    Fig("m_underutilisation", "Labour underutilisation rate", "Unemployed, underemployed and people who want work but are not "
        "looking, as a share of the extended labour force.", "%", 1, (0, 100)),
    Fig("m_ulc_yoy", "Unit labour costs on a year ago", "Labour cost per unit of output, against a year before.", "%", 1, (-60, 1000)),
    Fig("m_pay_yoy", "Wage growth (pay per employee on a year ago)", "Compensation per employee against a year before.",
        "%", 1, (-60, 1000), on=True),
    Fig("m_productivity_yoy", "Productivity on a year ago (output per worker)", "Real GDP per person employed against a year "
        "before.", "%", 1, (-60, 200)),
    Fig("m_job_vacancy_rate", "Job vacancy rate", "Open jobs as a share of all jobs (filled and open), business economy. Eurostat.",
        "%", 1, (0, 30)),
    Fig("avg_annual_wage_ppp", "Average annual wage (PPP US dollars, constant prices)", "Average annual wages per full-time "
        "equivalent employee, in US dollars at purchasing power parity, at constant prices. OECD.", "US$ PPP", 0, (0, 1e6),
        freq="A", on=True),
    Fig("avg_annual_wage_lcu", "Average annual wage (local currency)", "Average annual wages per full-time equivalent employee, "
        "local currency, current prices. OECD.", "local currency", 0, (0, 1e12), freq="A"),
    # households
    Fig("m_hh_saving_rate", "Household saving rate", "Households' gross saving as a share of their disposable income.",
        "%", 1, (-50, 80), on=True),
    Fig("m_real_income_growth", "Real disposable income per person, on the quarter", "Households' real gross disposable income "
        "per person against the quarter before.", "%", 1, (-50, 50)),
    Fig("m_real_spending_growth", "Real household spending per person, on the quarter", "Households' real final consumption per "
        "person against the quarter before.", "%", 1, (-50, 50)),
    # national accounts
    Fig("m_gdp_yoy", "GDP on a year ago (quarterly)", "Real GDP against the same quarter a year before.", "%", 1, (-60, 100), on=True),
    Fig("m_gfcf_yoy", "Investment (fixed capital) on a year ago", "Real gross fixed capital formation against a year before.",
        "%", 1, (-90, 300)),
    Fig("m_hh_consumption_yoy", "Household spending on a year ago", "Real household final consumption against a year before.",
        "%", 1, (-60, 100)),
    Fig("m_inventories", "Changes in inventories", "Change in firms' stocks in the quarter, local currency, current prices.",
        "local currency", 0, (-1e16, 1e16)),
    # governance and taxes
    Fig("wgi_corruption", "Control of corruption (World Bank)", "How far public power is not used for private gain: -2.5 (worst) "
        "to 2.5 (best). Worldwide Governance Indicators.", "score -2.5 to 2.5", 2, (-3, 3), freq="A", domain="governance", on=True),
    Fig("wgi_effectiveness", "Government effectiveness (World Bank)", "Quality of public services and policy: -2.5 to 2.5.",
        "score -2.5 to 2.5", 2, (-3, 3), freq="A", domain="governance"),
    Fig("wgi_stability", "Political stability (World Bank)", "Likelihood of unrest or politically motivated violence: -2.5 to 2.5.",
        "score -2.5 to 2.5", 2, (-3, 3), freq="A", domain="governance"),
    Fig("wgi_regulatory", "Regulatory quality (World Bank)", "How well rules let private business grow: -2.5 to 2.5.",
        "score -2.5 to 2.5", 2, (-3, 3), freq="A", domain="governance"),
    Fig("wgi_rule_of_law", "Rule of law (World Bank)", "Confidence in contracts, property rights, police and courts: -2.5 to 2.5.",
        "score -2.5 to 2.5", 2, (-3, 3), freq="A", domain="governance"),
    Fig("wgi_voice", "Voice and accountability (World Bank)", "Free elections, speech, association and media: -2.5 to 2.5.",
        "score -2.5 to 2.5", 2, (-3, 3), freq="A", domain="governance"),
    Fig("ti_cpi_score", "Corruption Perceptions Index (score)", "Transparency International's score: 0 (highly corrupt) to 100 "
        "(very clean).", "score 0-100", 0, (0, 100), freq="A", domain="governance", on=True),
    Fig("ti_cpi_rank", "Corruption Perceptions Index (rank)", "Transparency International's rank: 1 is the cleanest.",
        "rank", 0, (1, 250), freq="A", domain="governance"),
    Fig("corp_tax_rate", "Corporate tax rate", "Top statutory corporate income tax rate, central and local combined.",
        "%", 1, (0, 100), freq="A", on=True),
    # credit ratings (score: AAA/Aaa = 22 ... D = 1)
    Fig("credit_rating_sp", "Credit rating (S&P)", "S&P's long-term foreign-currency rating, as a score: AAA = 22, AA+ = 21 "
        "... BBB- = 13 (the last investment grade) ... D = 1.", "rating score", 0, (0, 22), freq="D", on=True),
    Fig("credit_rating_moodys", "Credit rating (Moody's)", "Moody's long-term foreign-currency rating, as a score: Aaa = 22 ... "
        "Baa3 = 13 ... C = 1.", "rating score", 0, (0, 22), freq="D"),
    Fig("credit_rating_fitch", "Credit rating (Fitch)", "Fitch's long-term foreign-currency rating, as a score: AAA = 22 ... "
        "BBB- = 13 ... D = 1.", "rating score", 0, (0, 22), freq="D"),
    Fig("credit_outlook_sp", "Credit rating outlook (S&P)", "1 positive, 0 stable, -1 negative.", "outlook", 0, (-1, 1), freq="D"),
    Fig("credit_outlook_moodys", "Credit rating outlook (Moody's)", "1 positive, 0 stable, -1 negative.", "outlook", 0, (-1, 1), freq="D"),
    Fig("credit_outlook_fitch", "Credit rating outlook (Fitch)", "1 positive, 0 stable, -1 negative.", "outlook", 0, (-1, 1), freq="D"),
    # fuel
    Fig("nz_petrol_price", "Petrol price, regular 91 (NZ)", "Average retail price of regular petrol, weekly. MBIE.",
        "NZ cents a litre", 1, (0, 2000), freq="W"),
    Fig("nz_premium_price", "Petrol price, premium 95 (NZ)", "Average retail price of premium petrol, weekly. MBIE.",
        "NZ cents a litre", 1, (0, 2000), freq="W"),
    Fig("nz_diesel_price", "Diesel price (NZ)", "Average retail price of diesel, weekly. MBIE.", "NZ cents a litre", 1, (0, 2000), freq="W"),
    Fig("home_ownership_rate", "Home ownership rate", "Share of people living in a home their household owns. Eurostat.",
        "%", 1, (0, 100), freq="A"),
]
VA = {"A": ("agri", "agriculture, forestry and fishing"), "BTE": ("industry", "industry (mining, factories, utilities)"),
      "C": ("manuf", "manufacturing"), "F": ("construction", "construction"),
      "GTI": ("trade", "trade, transport, hotels and restaurants"), "J": ("info", "information and communication"),
      "K": ("finance", "finance and insurance"), "L": ("property", "real estate"),
      "M_N": ("business", "professional and business services"), "OTQ": ("public", "public administration, education and health"),
      "RTU": ("other", "arts, recreation and other services")}
for _a, (_k, _w) in VA.items():
    F.append(Fig(f"m_va_{_k}_yoy", f"Output of {_w}, on a year ago", f"Real value added of {_w} against the same quarter a "
                 "year before (quarterly national accounts).", "%", 1, (-95, 1000), on=_k in ("manuf", "construction")))

FIGS = {f.id: f for f in F}


def listed(source_id: str, ids, series: str) -> list[dict]:
    out = []
    for fid in ids:
        f = FIGS[fid]
        out.append(indicator(fid, f.name, f.desc, f.unit, f.domain, source_id, f"{series}:{fid}", decimals=f.decimals,
                             bounds=f.bounds, frequency="M" if f.freq in ("M", "Q") else f.freq, default_on=f.on))
    return out


def mom(levels: dict[date, float], freq: str) -> dict[date, float]:
    """Growth on the period before (month or quarter)."""
    ds = sorted(levels)
    step = 1 if freq == "M" else 3
    out = {}
    for d in ds:
        y, m = divmod(d.year * 12 + d.month - 1 - step, 12)
        b = levels.get(date(y, m + 1, 1))
        if b and b > 0:
            out[d] = round(100 * (levels[d] / b - 1), 3)
    return out


def diff(levels: dict[date, float], freq: str) -> dict[date, float]:
    ds = sorted(levels)
    step = 1 if freq == "M" else 3
    out = {}
    for d in ds:
        y, m = divmod(d.year * 12 + d.month - 1 - step, 12)
        b = levels.get(date(y, m + 1, 1))
        if b is not None:
            out[d] = levels[d] - b
    return out


# ------------------------------------------------------------------------------- SDMX rules
@dataclass
class Rule:
    """One figure from an SDMX table: rows whose dimensions match `match` (code -> allowed codes,
    the first preferred), with `prefer` ranking the variants left (adjustment, age ...). `how`:
    value (as published), yoy / mom / diff (worked out from the level), scale (times 10^UNIT_MULT)."""
    fid: str
    match: dict[str, tuple[str, ...]]
    how: str = "value"
    prefer: dict[str, tuple[str, ...]] = field(default_factory=dict)
    scaled: bool = False


def _rank_of(v: str, pref: tuple[str, ...]) -> int:
    return pref.index(v) if v in pref else len(pref)


def sdmx_rows(data: list[dict], rules: list[Rule], out: DatedRows, area=_area, annual: bool = False,
              scheme: str = "iso3") -> set[str]:
    """Rows of an SDMX-CSV file (OECD with labels, Eurostat lower case) -> figures. Monthly wins over
    quarterly for the same country and figure; among matching variants the most preferred wins.
    Returns the figure ids found."""
    if not data:
        return set()
    h = list(data[0].keys())
    cols: dict[str, str | None] = {}

    def c(name: str) -> str | None:
        if name not in cols:
            cols[name] = _find(h, name) or _find(h, name.lower())
        return cols[name]

    a_col, p_col, v_col, mult_col = c("REF_AREA") or c("geo") or c("BORROWERS_CTY"), c("TIME_PERIOD"), c("OBS_VALUE"), c("UNIT_MULT")
    if not (a_col and p_col and v_col):
        raise ConnectorError("the table lacks REF_AREA (geo), TIME_PERIOD or OBS_VALUE")
    # (rule index, area, freq) -> variant rank -> {date: value}
    got: dict[tuple, dict[tuple, dict[date, float]]] = defaultdict(lambda: defaultdict(dict))
    for r in data:
        v = num(r[v_col])
        if v is None:
            continue
        per = str(r[p_col]).strip()
        if annual or re.fullmatch(r"\d{4}", per):
            if not re.fullmatch(r"\d{4}", per):
                continue
            ps = (date(int(per), 1, 1), "A")
        else:
            ps = period_start(per)
        if not ps:
            continue
        a = area(code(r[a_col]))
        if not a:
            continue
        for i, rule in enumerate(rules):
            ok = True
            for dim, allowed in rule.match.items():
                col = c(dim)
                if col is None or code(r[col]).upper() not in allowed:
                    ok = False
                    break
            if not ok:
                continue
            rank = tuple(_rank_of(code(r[c(d)]).upper() if c(d) else "", pref) for d, pref in rule.prefer.items())
            rank = tuple(_rank_of(code(r[c(d)]).upper(), allowed) for d, allowed in rule.match.items() if len(allowed) > 1) + rank
            val = v * (10 ** int(num(r[mult_col]) or 0)) if (rule.scaled and mult_col) else v
            got[(i, a, ps[1])][rank][ps[0]] = val
    have_m = {(i, a) for (i, a, f) in got if f == "M"}
    found: set[str] = set()
    best: dict[tuple, dict[date, float]] = {}  # (fid, area, freq) -> values (first rule wins per date)
    for (i, a, f), by in sorted(got.items(), key=lambda kv: kv[0][0]):
        if f == "Q" and (i, a) in have_m:
            continue
        rule = rules[i]
        vals = by[min(by)]
        if rule.how == "yoy":
            vals = yoy(vals, f)
        elif rule.how == "mom":
            vals = mom(vals, f)
        elif rule.how == "diff":
            vals = diff(vals, f)
        k = (rule.fid, a, f)
        cur = best.setdefault(k, {})
        for d, x in vals.items():
            cur.setdefault(d, x)
    have_mf = {(fid, a) for (fid, a, f) in best if f == "M"}
    for (fid, a, f), vals in best.items():
        if f == "Q" and (fid, a) in have_mf:
            continue
        for d, x in vals.items():
            out.add("iso3" if a in ("eu", "euro-area") else scheme, a, fid, d, round(x, 6), freq=f)
            found.add(fid)
    return found


# ------------------------------------------------------------------------------- OECD tables
T, Z = "_T", "_Z"
OECD_TABLES: dict[str, tuple[str, list[Rule], bool]] = {
    # file: (url, rules, annual)
    "prices.csv": (OECD + "OECD.SDD.TPS,DSD_PRICES@DF_PRICES_ALL,1.0/.M+Q.N+HICP.CPI.._T+CP01+_TXCP01_NRG+CP045_0722+CP041T043.."
                   "GY+G1+_Z?startPeriod=2000-01&format=csvfilewithlabels", [
        Rule("m_cpi_index", {"METHODOLOGY": ("N",), "EXPENDITURE": (T,), "TRANSFORMATION": (Z,), "UNIT_MEASURE": ("IX",)},
             prefer={"ADJUSTMENT": ("N", "S")}),
        Rule("m_cpi_mom", {"METHODOLOGY": ("N",), "EXPENDITURE": (T,), "TRANSFORMATION": ("G1",)}, prefer={"ADJUSTMENT": ("N", "S")}),
        Rule("m_cpi_mom", {"METHODOLOGY": ("N",), "EXPENDITURE": (T,), "TRANSFORMATION": (Z,), "UNIT_MEASURE": ("IX",)}, how="mom",
             prefer={"ADJUSTMENT": ("N", "S")}),
        Rule("m_core_cpi_yoy", {"METHODOLOGY": ("N",), "EXPENDITURE": ("_TXCP01_NRG",), "TRANSFORMATION": ("GY",)},
             prefer={"ADJUSTMENT": ("N", "S")}),
        Rule("m_food_cpi_yoy", {"METHODOLOGY": ("N",), "EXPENDITURE": ("CP01",), "TRANSFORMATION": ("GY",)},
             prefer={"ADJUSTMENT": ("N", "S")}),
        Rule("m_energy_cpi_yoy", {"METHODOLOGY": ("N",), "EXPENDITURE": ("CP045_0722",), "TRANSFORMATION": ("GY",)},
             prefer={"ADJUSTMENT": ("N", "S")}),
        Rule("m_housing_cpi_yoy", {"METHODOLOGY": ("N",), "EXPENDITURE": ("CP041T043",), "TRANSFORMATION": ("GY",)},
             prefer={"ADJUSTMENT": ("N", "S")}),
        Rule("m_hicp_yoy", {"METHODOLOGY": ("HICP",), "EXPENDITURE": (T,), "TRANSFORMATION": ("GY",)}, prefer={"ADJUSTMENT": ("N", "S")}),
        Rule("m_hicp_mom", {"METHODOLOGY": ("HICP",), "EXPENDITURE": (T,), "TRANSFORMATION": ("G1",)}, prefer={"ADJUSTMENT": ("N", "S")}),
    ], False),
    "finmark.csv": (OECD + "OECD.SDD.STES,DSD_STES@DF_FINMARK,4.0/.M.IRSTCI.......?startPeriod=2000-01&format=csvfilewithlabels", [
        Rule("m_rate_interbank", {"MEASURE": ("IRSTCI",)}),
    ], False),
    "money.csv": (OECD + "OECD.SDD.STES,DSD_STES@DF_MONAGG,4.0/.M+Q.MANM+MABM.XDC......?startPeriod=2000-01"
                  "&format=csvfilewithlabels", [
        Rule("m_m1", {"MEASURE": ("MANM",), "UNIT_MEASURE": ("XDC",)}, prefer={"ADJUSTMENT": ("Y", "N")}, scaled=True),
        Rule("m_m3", {"MEASURE": ("MABM",), "UNIT_MEASURE": ("XDC",)}, prefer={"ADJUSTMENT": ("Y", "N")}, scaled=True),
        Rule("m_m1_yoy", {"MEASURE": ("MANM",), "UNIT_MEASURE": ("XDC",)}, how="yoy", prefer={"ADJUSTMENT": ("N", "Y")}),
        Rule("m_m3_yoy", {"MEASURE": ("MABM",), "UNIT_MEASURE": ("XDC",)}, how="yoy", prefer={"ADJUSTMENT": ("N", "Y")}),
    ], False),
    "production.csv": (OECD + "OECD.SDD.STES,DSD_STES@DF_INDSERV,4.3/.M+Q.PRVM+WSDW+TOCAPA+PRIN+PPI.......?startPeriod=2000-01"
                       "&format=csvfilewithlabels", [
        Rule("m_manuf_yoy", {"MEASURE": ("PRVM",), "ACTIVITY": ("C",)}, how="yoy", prefer={"ADJUSTMENT": ("Y", "N")}),
        Rule("m_mining_yoy", {"MEASURE": ("PRVM",), "ACTIVITY": ("B",)}, how="yoy", prefer={"ADJUSTMENT": ("Y", "N")}),
        Rule("m_utilities_yoy", {"MEASURE": ("PRVM",), "ACTIVITY": ("D",)}, how="yoy", prefer={"ADJUSTMENT": ("Y", "N")}),
        Rule("m_construction_yoy", {"MEASURE": ("PRVM",), "ACTIVITY": ("F", "F41")}, how="yoy", prefer={"ADJUSTMENT": ("Y", "N")}),
        Rule("m_ip_mom", {"MEASURE": ("PRVM",), "ACTIVITY": ("BTE", "B_TO_E", "B-E"), "ADJUSTMENT": ("Y", "S")}, how="mom"),
        Rule("m_starts_yoy", {"MEASURE": ("WSDW",)}, how="yoy", prefer={"ADJUSTMENT": ("N", "Y")}),
        Rule("m_car_regs_count", {"MEASURE": ("TOCAPA",), "UNIT_MEASURE": ("VEH",)}, prefer={"ADJUSTMENT": ("N", "Y")}, scaled=True),
    ], False),
    "surveys.csv": (OECD + "OECD.SDD.STES,DSD_STES@DF_BTS,4.0/.M+Q.CURT.......?startPeriod=2000-01&format=csvfilewithlabels", [
        Rule("m_capacity_util", {"MEASURE": ("CURT",), "ACTIVITY": ("C", "BTE", "_Z")}),
    ], False),
    "labour.csv": (OECD + "OECD.SDD.TPS,DSD_LFS@DF_IALFS_INDIC,1.0/.EMP+UNE+UNE_M+EMP_WAP+LF_WAP+UNE_LT+LF+UNE_LF+UNE_LF_M..._Z.Y."
                   "_T.Y_GE15+Y15T64+Y15T74+Y15T24._Z.M+Q?startPeriod=2000-01&format=csvfilewithlabels", [
        Rule("m_employed", {"MEASURE": ("EMP",), "UNIT_MEASURE": ("PS",), "SEX": (T,), "AGE": ("Y_GE15", "Y15T74", "Y15T64")},
             scaled=True),
        Rule("m_employment_change", {"MEASURE": ("EMP",), "UNIT_MEASURE": ("PS",), "SEX": (T,), "AGE": ("Y_GE15", "Y15T74", "Y15T64")},
             how="diff", scaled=True),
        Rule("m_unemployed", {"MEASURE": ("UNE", "UNE_M"), "UNIT_MEASURE": ("PS",), "SEX": (T,),
                              "AGE": ("Y_GE15", "Y15T74", "Y15T64")}, scaled=True),
        Rule("m_emp_rate", {"MEASURE": ("EMP_WAP",), "SEX": (T,), "AGE": ("Y15T64",)}),
        Rule("m_participation", {"MEASURE": ("LF_WAP",), "SEX": (T,), "AGE": ("Y15T64",)}),
        Rule("m_youth_unemployment", {"MEASURE": ("UNE_LF_M", "UNE_LF"), "SEX": (T,), "AGE": ("Y15T24",)}),
    ], False),
    "households.csv": (OECD + "OECD.SDD.NAD,DSD_HHDASH@DF_HHDASH_INDIC,1.1/Q..B8GS1M_B6GA+B6GS1M_R_POP_GR+P3S1M_R_POP_GR+LAB_UR6."
                       "?startPeriod=2000-Q1&format=csvfilewithlabels", [
        Rule("m_hh_saving_rate", {"MEASURE": ("B8GS1M_B6GA",)}, prefer={"ADJUSTMENT": ("Y", "N")}),
        Rule("m_real_income_growth", {"MEASURE": ("B6GS1M_R_POP_GR",)}, prefer={"ADJUSTMENT": ("Y", "N")}),
        Rule("m_real_spending_growth", {"MEASURE": ("P3S1M_R_POP_GR",)}, prefer={"ADJUSTMENT": ("Y", "N")}),
        Rule("m_underutilisation", {"MEASURE": ("LAB_UR6",)}, prefer={"ADJUSTMENT": ("Y", "N")}),
    ], False),
    "unit_labour.csv": (OECD + "OECD.SDD.TPS,DSD_PDB@DF_PDB_ULC_Q,1.0/.Q.ULCE+LCEMP+GDPEMP._T...GY..?startPeriod=2000-Q1"
                        "&format=csvfilewithlabels", [
        Rule("m_ulc_yoy", {"MEASURE": ("ULCE",), "TRANSFORMATION": ("GY",)}, prefer={"ADJUSTMENT": ("S", "N")}),
        Rule("m_pay_yoy", {"MEASURE": ("LCEMP",), "TRANSFORMATION": ("GY",)}, prefer={"PRICE_BASE": ("V", "Q"), "ADJUSTMENT": ("S", "N")}),
        Rule("m_productivity_yoy", {"MEASURE": ("GDPEMP",), "TRANSFORMATION": ("GY",)},
             prefer={"PRICE_BASE": ("Q", "V"), "ADJUSTMENT": ("S", "N")}),
    ], False),
    "business.csv": (OECD + "OECD.SDD.TPS,DSD_TIE@DF_TIE,1.1/M+Q..BANKRUPTCIES+ENTRIES.....?startPeriod=2005-01"
                     "&format=csvfilewithlabels", [
        Rule("m_bankruptcies", {"MEASURE": ("BANKRUPTCIES",), "ACTIVITY": (T, "BTNXK", "BTN", "BTE")},
             prefer={"ADJUSTMENT": ("N", "Y"), "SIZE_CLASS": (T,), "LEGAL_FORM": (T,)}),
        Rule("m_bankruptcies_yoy", {"MEASURE": ("BANKRUPTCIES",), "ACTIVITY": (T, "BTNXK", "BTN", "BTE")}, how="yoy",
             prefer={"ADJUSTMENT": ("N", "Y"), "SIZE_CLASS": (T,), "LEGAL_FORM": (T,)}),
        Rule("m_business_entries", {"MEASURE": ("ENTRIES",), "ACTIVITY": (T, "BTNXK", "BTN", "BTE")},
             prefer={"ADJUSTMENT": ("N", "Y"), "SIZE_CLASS": (T,), "LEGAL_FORM": (T,)}),
    ], False),
    "national_accounts.csv": (OECD + "OECD.SDD.NAD,DSD_NAMAIN1@DF_QNA,1.1/Q.Y....B1GQ+B1G+P51G+P31+P52.......?startPeriod=2000-Q1"
                              "&format=csvfilewithlabels", [
        Rule("m_gdp_yoy", {"TRANSACTION": ("B1GQ",), "PRICE_BASE": ("LR", "L")}, how="yoy", prefer={"UNIT_MEASURE": ("XDC",)}),
        Rule("m_gfcf_yoy", {"TRANSACTION": ("P51G",), "PRICE_BASE": ("LR", "L")}, how="yoy",
             prefer={"SECTOR": ("S1",), "ACTIVITY": (T, Z)}),
        Rule("m_hh_consumption_yoy", {"TRANSACTION": ("P31",), "PRICE_BASE": ("LR", "L")}, how="yoy",
             prefer={"SECTOR": ("S1M", "S14_S15", "S14", "S1")}),
        Rule("m_inventories", {"TRANSACTION": ("P52",), "PRICE_BASE": ("V",), "UNIT_MEASURE": ("XDC",)}, scaled=True),
    ] + [Rule(f"m_va_{k}_yoy", {"TRANSACTION": ("B1G",), "ACTIVITY": (a,), "PRICE_BASE": ("LR", "L")}, how="yoy")
         for a, (k, _) in VA.items()], False),
    "wages.csv": (OECD + "OECD.ELS.SAE,DSD_EARNINGS@AV_AN_WAGE,1.0/.WG.....?format=csvfilewithlabels", [
        Rule("avg_annual_wage_ppp", {"UNIT_MEASURE": ("USD_PPP",), "PRICE_BASE": ("Q",)}),
        Rule("avg_annual_wage_lcu", {"PRICE_BASE": ("V",)}, prefer={"UNIT_MEASURE": ("USD_PPP", "USD")}),
    ], True),
    "corporate_tax.csv": (OECD + "OECD.CTP.TPS,DSD_TAX_CIT@DF_CIT,2.0/.A.CIT_C.......?format=csvfilewithlabels", [
        Rule("corp_tax_rate", {"MEASURE": ("CIT_C",)}, prefer={"SECTOR": ("S13", "S1311")}),
    ], True),
}


class OECDEcon(Connector):
    source_id = "oecd_econ"
    switch = "econ_more_fetch"
    fetch_every_days = 7
    stage_version = 2  # 2: the euro area (EA20) on euro-area, the EU (EU27_2020) on eu, no longer mixed on eu
    pause = OECD_PAUSE

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m-%d")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        ok, errors = [], []
        for i, (name, (url, _, _)) in enumerate(OECD_TABLES.items()):
            if i and self.pause:
                time.sleep(self.pause)
            try:
                self.get(url, raw_dir / name, timeout=300)
                ok.append(name)
            except ConnectorError as exc:
                errors.append(f"{name}: {exc}")
        if not ok:
            raise ConnectorError(f"oecd_econ: no OECD table could be downloaded ({'; '.join(errors[:2])})")
        if errors:
            log.warning("oecd_econ: %d tables kept from the last download: %s", len(errors), "; ".join(errors[:3]))
        return f"{OECD} ({len(ok)} of {len(OECD_TABLES)} tables)"

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        out, found = DatedRows(), set()
        for name, (_, rules, annual) in OECD_TABLES.items():
            p = raw_dir / name
            if not p.exists():
                p = self.earlier_copy(raw_dir, name) or p
            if not p.exists():
                continue
            data = read_csv(p)
            if name == "wages.csv":  # local currency: any unit but PPP and US dollars
                for r in data:
                    u = _find(list(r.keys()), "UNIT_MEASURE")
                    if u and code(r[u]).upper() not in ("USD_PPP", "USD"):
                        r[u] = "LCU"
                rules = [rules[0], Rule("avg_annual_wage_lcu", {"PRICE_BASE": ("V",), "UNIT_MEASURE": ("LCU",)})]
            try:
                found |= sdmx_rows(data, rules, out, annual=annual)
            except ConnectorError as exc:
                log.warning("oecd_econ: %s: %s", name, exc)
        if not found:
            raise ConnectorError(f"oecd_econ: no values read from {raw_dir}")
        self.listed_indicators = listed(self.source_id, [f for f in FIGS if f in found], "OECD")
        return out.stage(con, self.source_id, vintage)


# ------------------------------------------------------------------------------- BIS
BIS = "https://stats.bis.org/api/v2/data/dataflow/BIS/"
BIS_TABLES = {
    "cbta.csv": BIS + "WS_CBTA/1.0/M.?format=csv&startPeriod=2000-01",
    "credit.csv": BIS + "WS_TC/2.0/Q..P.A.M.770.A?format=csv&startPeriod=2000-01",
}


def _bis_area(a: str) -> str | None:
    a = a.upper()
    if a in ("XM", "U2", "5C"):
        return "eu"
    return a if entity_for("iso2", a) else None


class BISMore(Connector):
    source_id = "bis_more"
    switch = "econ_more_fetch"
    fetch_every_days = 14

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m-%d")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        ok = []
        for name, url in BIS_TABLES.items():
            try:
                self.get(url, raw_dir / name, timeout=300)
                ok.append(url)
            except ConnectorError as exc:
                log.warning("bis_more: %s not downloaded (%s)", name, exc)
        if not ok:
            raise ConnectorError("bis_more: neither BIS table could be downloaded")
        return " ".join(ok)

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        out, found = DatedRows(), set()
        rules = {
            "cbta.csv": [Rule("cb_assets_usd", {"UNIT_MEASURE": ("USD",), "TRANSFORMATION": ("N",)}, scaled=True),
                         Rule("cb_assets_lcu", {"UNIT_MEASURE": ("XDC",), "TRANSFORMATION": ("N",)}, scaled=True)],
            "credit.csv": [Rule("m_private_credit_gdp", {"TC_BORROWERS": ("P",), "UNIT_TYPE": ("770",)})],
        }
        for name, rs in rules.items():
            p = raw_dir / name
            if not p.exists():
                p = self.earlier_copy(raw_dir, name) or p
            if p.exists():
                found |= sdmx_rows(read_csv(p), rs, out, area=_bis_area, scheme="iso2")
        if not found:
            raise ConnectorError(f"bis_more: no values read from {raw_dir}")
        self.listed_indicators = listed(self.source_id, [f for f in FIGS if f in found], "BIS")
        return out.stage(con, self.source_id, vintage)


# ------------------------------------------------------------------------------- Eurostat
ESTAT = "https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/data/"
ESTAT_TABLES = {
    "jvs.csv": (ESTAT + "jvs_q_r21/Q.B-T.TOTAL.SA+NSA.JVR.?format=SDMX-CSV&startPeriod=2008-Q1",
                [Rule("m_job_vacancy_rate", {"nace_r2_1": ("B-T",), "indic_em": ("JVR",)}, prefer={"s_adj": ("SA", "NSA")}),
                 Rule("m_job_vacancy_rate", {"nace_r2": ("B-S",), "indic_em": ("JVR",)}, prefer={"s_adj": ("SA", "NSA")})], False),
    "tenure.csv": (ESTAT + "ilc_lvho02/A.TOTAL.TOTAL.OWN.PC.?format=SDMX-CSV&startPeriod=2003",
                   [Rule("home_ownership_rate", {"tenure": ("OWN",), "unit": ("PC",)},
                         prefer={"hhcomp": ("TOTAL",), "rskpovth": ("TOTAL",)})], True),
}


ESTAT_GROUPS = {"EA": "euro-area", "EU27_2020": "eu"}


def _with_newest_euro_area(rows: list[dict]) -> list[dict]:
    """The rows with one euro area: a new composition (EA21) comes with its whole history, and the ones
    before it (EA20) stop a few months later, so only the newest in the table is kept, as EA."""
    geo = next((h for h in (rows[0] if rows else {}) if h.lower() == "geo"), None)
    if not geo:
        return rows
    have = {code(r[geo]).upper() for r in rows}
    newest = max((a for a in have if re.fullmatch(r"EA\d\d", a)), default=None)
    if not newest:
        return rows
    return [{**r, geo: "EA"} if code(r[geo]).upper() == newest else r for r in rows
            if not re.fullmatch(r"EA(\d\d)?", a := code(r[geo]).upper()) or a == newest]


def _estat_area(a: str) -> str | None:
    a = a.upper()
    if a in ESTAT_GROUPS:
        return ESTAT_GROUPS[a]
    a = {"EL": "GR", "UK": "GB"}.get(a, a)
    return a if len(a) == 2 and entity_for("iso2", a) else None


class EurostatLabour(Connector):
    source_id = "eurostat_labour"
    switch = "econ_more_fetch"
    fetch_every_days = 30
    stage_version = 3  # 3: the newest euro area (EA21); 2: the euro area on euro-area, the EU on eu (both were filed as eu)
    fetch_version = 2  # 2: job vacancies from the NACE Rev. 2.1 table

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m-%d")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        ok = []
        for name, (url, _, _) in ESTAT_TABLES.items():
            try:
                self.get(url, raw_dir / name, timeout=300)
                ok.append(url)
            except ConnectorError as exc:
                log.warning("eurostat_labour: %s not downloaded (%s)", name, exc)
        if not ok:
            raise ConnectorError("eurostat_labour: no Eurostat table could be downloaded")
        return " ".join(ok)

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        out, found = DatedRows(), set()
        for name, (_, rules, annual) in ESTAT_TABLES.items():
            p = raw_dir / name
            if not p.exists():
                p = self.earlier_copy(raw_dir, name) or p
            if p.exists():
                found |= sdmx_rows(_with_newest_euro_area(read_csv(p)), rules, out, area=_estat_area, annual=annual, scheme="iso2")
        if not found:
            raise ConnectorError(f"eurostat_labour: no values read from {raw_dir}")
        self.listed_indicators = listed(self.source_id, [f for f in FIGS if f in found], "Eurostat")
        return out.stage(con, self.source_id, vintage)


# ------------------------------------------------------------------------------- Eurostat HICP
# Eurostat's monthly harmonised prices (HICP). From January 2026 Eurostat moved the HICP to a new
# classification (ECOICOP ver. 2, dimension coicop18) and the base 2025 = 100, in new tables
# (prc_hicp_minr); the old ones (prc_hicp_manr, prc_hicp_mmor) stopped at December 2025, and so did
# the OECD's copies of the EU countries' prices. coicop18: TOTAL all items, CP01 food and
# non-alcoholic drinks, NRG energy, TOT_X_NRG_FOOD all items but energy, food, alcohol and tobacco,
# CP04 housing, water, electricity, gas and other fuels. unit: RCH_A on a year ago, RCH_M on the
# month before.
HICP_URL = (ESTAT + "prc_hicp_minr/M.RCH_A+RCH_M.TOTAL+CP01+NRG+TOT_X_NRG_FOOD+CP04."
            "?format=SDMX-CSV&startPeriod=2000-01")
HICP_RULES = [
    Rule("m_hicp_yoy", {"unit": ("RCH_A",), "coicop18": ("TOTAL",)}),
    Rule("m_hicp_mom", {"unit": ("RCH_M",), "coicop18": ("TOTAL",)}),
    # the same figures under the general inflation ids, so the Economy now card and charts have the
    # EU, the euro area and each EU country up to last month (shown as a second source where the
    # OECD or the World Bank has the country's own consumer price index)
    Rule("m_cpi_yoy", {"unit": ("RCH_A",), "coicop18": ("TOTAL",)}),
    Rule("m_cpi_mom", {"unit": ("RCH_M",), "coicop18": ("TOTAL",)}),
    Rule("m_core_cpi_yoy", {"unit": ("RCH_A",), "coicop18": ("TOT_X_NRG_FOOD",)}),
    Rule("m_food_cpi_yoy", {"unit": ("RCH_A",), "coicop18": ("CP01",)}),
    Rule("m_energy_cpi_yoy", {"unit": ("RCH_A",), "coicop18": ("NRG",)}),
    Rule("m_housing_cpi_yoy", {"unit": ("RCH_A",), "coicop18": ("CP04",)}),
]
# Producer prices in industry (mining to water supply, all markets), on a year ago. The United Kingdom's
# stop in 2020, so they are left out.
PPI_URL = ESTAT + "sts_inpp_m/M.PRC_PRR.B-E36.NSA.PCH_SM.?format=SDMX-CSV&startPeriod=2000-01"
PPI_RULES = [Rule("m_ppi_yoy", {"unit": ("PCH_SM",), "nace_r2": ("B-E36",)})]
# EA is the euro area as it is each month (Bulgaria from 2026); EU27_2020 the EU of 27. The fixed
# compositions (EA19, EA20) and the old EU28 are left out so each entity has one series.
HICP_GROUPS = {"EA": "euro-area", "EU27_2020": "eu"}


def _hicp_area(a: str) -> str | None:
    a = a.upper()
    if a in HICP_GROUPS:
        return HICP_GROUPS[a]
    if a.startswith(("EA", "EU")) or a == "US":  # US: Eurostat's experimental HICP for the United States
        return None
    a = {"EL": "GR", "UK": "GB"}.get(a, a)
    return a if len(a) == 2 and entity_for("iso2", a) else None


class EurostatHICP(Connector):
    source_id = "eurostat_hicp"
    switch = "econ_monthly_fetch"
    fetch_every_days = 7
    fetch_version = 2  # 2: producer prices added

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m-%d")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        self.get(HICP_URL, raw_dir / "hicp.csv", timeout=600)  # about 10 MB; Eurostat takes two or three minutes
        try:
            self.get(PPI_URL, raw_dir / "ppi.csv", timeout=300)
        except ConnectorError as exc:
            log.warning("eurostat_hicp: producer prices not downloaded, the last copy is used (%s)", exc)
            return HICP_URL
        return f"{HICP_URL} {PPI_URL}"

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        p = raw_dir / "hicp.csv"
        if not p.exists():
            p = self.earlier_copy(raw_dir, "hicp.csv") or p
        if not p.exists():
            raise ConnectorError(f"eurostat_hicp: hicp.csv not found in {raw_dir}")
        out = DatedRows()
        found = sdmx_rows(read_csv(p), HICP_RULES, out, area=_hicp_area, scheme="iso2")
        if not found:
            raise ConnectorError(f"eurostat_hicp: no values read from {p.name} (has Eurostat changed the prc_hicp_minr "
                                 "table's columns: unit, coicop18, geo?)")
        self.listed_indicators = (listed(self.source_id, [f for f in FIGS if f in found], "Eurostat HICP")
                                  + ([figure("m_cpi_yoy", self.source_id, "prc_hicp_minr:TOTAL")] if "m_cpi_yoy" in found else []))
        p = raw_dir / "ppi.csv"
        if not p.exists():
            p = self.earlier_copy(raw_dir, "ppi.csv") or p
        if p.exists():
            rows = [r for r in _with_newest_euro_area(read_csv(p)) if code(r.get("geo", "")).upper() != "UK"]
            if sdmx_rows(rows, PPI_RULES, out, area=_estat_area, scheme="iso2"):
                self.listed_indicators.append(figure("m_ppi_yoy", self.source_id, "sts_inpp_m:B-E36"))
        return out.stage(con, self.source_id, vintage)


# ------------------------------------------------------------------------------- FRED (US)
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={id}"
# series -> (entity, id, name, description, unit, decimals, freq, scale)
FRED_US: dict[str, tuple[str, str, str, str, str, int, str, float]] = {
    "PAYEMS": ("USA", "us_payrolls", "Non-farm payrolls (US)", "Jobs on non-farm payrolls, seasonally adjusted.", "jobs", 0, "M", 1e3),
    "ICSA": ("USA", "us_jobless_claims", "Initial jobless claims (US)", "New claims for unemployment insurance in the week, "
             "seasonally adjusted.", "claims", 0, "W", 1),
    "JTSJOL": ("USA", "us_job_openings", "Job openings (US, JOLTS)", "Open jobs on the last business day of the month.",
               "jobs", 0, "M", 1e3),
    "HOUST": ("USA", "us_housing_starts", "Housing starts (US)", "New homes started, at a seasonally adjusted annual rate.",
              "homes a year", 0, "M", 1e3),
    "PERMIT": ("USA", "us_building_permits", "Building permits (US)", "New homes authorised, seasonally adjusted annual rate.",
               "homes a year", 0, "M", 1e3),
    "AMTMNO": ("USA", "us_factory_orders", "Factory orders (US)", "New orders for manufactured goods in the month.",
               "US$", 0, "M", 1e6),
    "NEWORDER": ("USA", "us_core_orders", "Core capital goods orders (US)", "New orders for non-defence capital goods "
                 "excluding aircraft: firms' investment plans.", "US$", 0, "M", 1e6),
    "TCU": ("USA", "us_capacity_util", "Capacity utilisation (US)", "Share of industrial capacity in use.", "%", 1, "M", 1),
    "CP": ("USA", "us_corporate_profits", "Corporate profits (US)", "Corporate profits after tax, seasonally adjusted annual rate.",
           "US$ a year", 0, "Q", 1e9),
    "TOTALSL": ("USA", "us_consumer_credit", "Consumer credit (US)", "Consumer credit owed (cards, car and student loans).",
                "US$", 0, "M", 1e9),
    "PSAVERT": ("USA", "us_saving_rate", "Personal saving rate (US)", "Saving as a share of disposable personal income.", "%", 1, "M", 1),
    "DSPIC96": ("USA", "us_real_disp_income", "Real disposable personal income (US)", "After tax and inflation, annual rate, "
                "chained 2017 dollars.", "US$ a year", 0, "M", 1e9),
    "PCE": ("USA", "us_consumer_spending", "Personal consumption spending (US)", "Annual rate.", "US$ a year", 0, "M", 1e9),
    "MICH": ("USA", "us_infl_expect_1y", "Inflation expected a year ahead (US, Michigan survey)", "Median expected price change "
             "over the next 12 months, households.", "%", 1, "M", 1),
    "T10YIE": ("USA", "us_breakeven_10y", "10-year breakeven inflation (US)", "Inflation the bond market expects over 10 years "
               "(nominal less inflation-protected yield).", "%", 2, "D", 1),
    "WALCL": ("USA", "us_fed_assets", "Federal Reserve balance sheet", "The Fed's total assets, Wednesday level.", "US$", 0, "W", 1e6),
    "M2SL": ("USA", "us_m2", "Money supply M2 (US)", "M2, seasonally adjusted.", "US$", 0, "M", 1e9),
    "GASREGW": ("USA", "us_petrol_price", "Petrol price, regular (US)", "Average retail price of regular petrol, weekly.",
                "US$ a gallon", 2, "W", 1),
    "PPIFID": ("USA", "us_ppi", "Producer prices, final demand (US)", "What US producers get for goods, services and "
               "construction sold for final use, not seasonally adjusted.", "index, Nov 2009 = 100", 1, "M", 1),
    "CBBTCUSD": ("world", "mk_bitcoin", "Bitcoin price", "Bitcoin in US dollars, daily (Coinbase).", "US$", 0, "D", 1),
    "CBETHUSD": ("world", "mk_ether", "Ether price", "Ether in US dollars, daily (Coinbase).", "US$", 0, "D", 1),
}


def fred_points(text: str) -> list[tuple[date, float]]:
    out = []
    rdr = csv.reader(io.StringIO(text))
    next(rdr, None)
    for row in rdr:
        if len(row) >= 2 and (d := parse_day(row[0])) and (v := num(row[1])) is not None:
            out.append((d, v))
    return out


class FREDUS(Connector):
    source_id = "fred_us"
    switch = "econ_more_fetch"
    fetch_every_days = 1
    fetch_version = 2  # 2: producer prices added

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m-%d")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        ok, errors = [], []
        for sid in FRED_US:
            try:
                why = fred.fetch_or_keep(self, sid, raw_dir / f"{sid}.csv", timeout=60)
                ok.append(sid)
                if why:
                    errors.append(f"{sid}: {why}")
            except ConnectorError as exc:
                errors.append(f"{sid}: {exc}")
        if not ok:
            raise ConnectorError(f"fred_us: no FRED series could be downloaded ({'; '.join(errors[:2])})")
        if errors:
            log.warning("fred_us: %d series skipped: %s", len(errors), "; ".join(errors[:3]))
        return f"{FRED} ({len(ok)} series)"

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        out, found = DatedRows(), []
        for sid, (ent, ind, *_rest) in FRED_US.items():
            p = raw_dir / f"{sid}.csv"
            if not p.exists():
                p = self.earlier_copy(raw_dir, p.name) or p
            if not p.exists():
                continue
            freq, scale = _rest[4], _rest[5]
            for d, v in fred_points(p.read_text(encoding="utf-8-sig")):
                out.add("iso3", ent, ind, d, v * scale, freq="D" if freq == "W" else freq)  # weekly kept by day
            found.append(sid)
            if sid == "PAYEMS":  # the monthly change, as reported
                pts = dict(fred_points(p.read_text(encoding="utf-8-sig")))
                for d, v in diff(pts, "M").items():
                    out.add("iso3", ent, "us_payrolls_change", d, v * scale, freq="M")
            if sid == "PPIFID":  # under the general id too, beside other countries' producer prices
                for d, v in yoy(dict(fred_points(p.read_text(encoding="utf-8-sig"))), "M").items():
                    out.add("iso3", ent, "m_ppi_yoy", d, v, freq="M")
        if not found:
            raise ConnectorError(f"fred_us: no series read from {raw_dir}")
        lst = []
        for sid in found:
            ent, ind, name, desc, unit, dec, freq, _ = FRED_US[sid]
            lst.append(indicator(ind, name, desc + " FRED.", unit, "markets" if ind.startswith("mk_") else "economy",
                                 self.source_id, sid, decimals=dec, default_on=ind in ("us_payrolls_change", "mk_bitcoin"),
                                 frequency="M" if freq == "Q" else freq))
            if sid == "PAYEMS":
                lst.append(indicator("us_payrolls_change", "Payrolls change (US)", "Jobs added to non-farm payrolls in the "
                                     "month (the change on the month before). FRED.", "jobs", "economy", self.source_id,
                                     "PAYEMS (change)", decimals=0, frequency="M"))
            if sid == "PPIFID":
                lst.append(figure("m_ppi_yoy", self.source_id, "PPIFID (on a year ago)"))
        self.listed_indicators = lst
        return out.stage(con, self.source_id, vintage)


# ------------------------------------------------------------------------------- Stats NZ building consents
CONSENTS_SITE = "https://www.stats.govt.nz"
CONSENTS_PAGE = CONSENTS_SITE + "/information-releases/building-consents-issued-{month}-{year}/"
CONSENTS_LINK = re.compile(r"/assets/[^\"&\s]*?/building-consents-issued-[a-z]+-\d{4}\.xlsx", re.IGNORECASE)
CONSENTS_SERIES = "1100A1A"  # new dwellings of every kind, actual number (Table 2)
MONTH_NAMES = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
               "november", "december")


def read_consents(rows: list[list]) -> dict[date, float]:
    """Homes consented each month from Table 2: the year is only on its first month, and the months are
    short names (Sept). The column is found by Stats NZ's series reference."""
    texts = [[str(c).strip() if c is not None else "" for c in r] for r in rows]
    at = next(((i, r.index(CONSENTS_SERIES)) for i, r in enumerate(texts) if CONSENTS_SERIES in r), None)
    if at is None:
        return {}
    out, year = {}, None
    for r, raw in zip(texts[at[0] + 1:], rows[at[0] + 1:]):
        left = [c for c in r[:at[1]] if c]
        if left and (m := re.fullmatch(r"(\d{4})(?:\.0)?", left[0])):
            year = int(m.group(1))
        month = next((i for c in left for i, n in enumerate(MONTH_NAMES, 1) if len(c) >= 3 and n.startswith(c.lower())), None)
        v = num(raw[at[1]]) if len(raw) > at[1] else None
        if year and month and v is not None:
            out[date(year, month, 1)] = v
    return out


class StatsNZConsents(Connector):
    source_id = "statsnz_consents"
    switch = "econ_monthly_fetch"
    fetch_every_days = 7

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        today, page = date.today(), raw_dir / "_page.html"
        y, m, why = today.year, today.month, ""
        try:
            for _ in range(5):  # a month's figures come out about five weeks after it ends
                y, m = (y - 1, 12) if m == 1 else (y, m - 1)
                try:
                    self.get(CONSENTS_PAGE.format(month=MONTH_NAMES[m - 1], year=y), page, cached=False)
                except ConnectorError as exc:
                    why = str(exc)
                    continue
                hit = CONSENTS_LINK.search(page.read_text(encoding="utf-8", errors="ignore").replace("\\/", "/"))
                if hit:
                    self.get(CONSENTS_SITE + hit.group(0), raw_dir / "building_consents.xlsx")
                    return CONSENTS_SITE + hit.group(0)
                why = "the release page has no Excel link"
        finally:
            page.unlink(missing_ok=True)
        raise ConnectorError(f"statsnz_consents: no Building consents issued release found for the last five months ({why})")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        files = sorted(raw_dir.glob("*.xlsx"))
        homes: dict[date, float] = {}
        for f in files:
            for name in xlsx_sheet_names(f):
                homes = homes or read_consents(xlsx_rows(f, name))
        if not homes:
            raise ConnectorError(f"statsnz_consents: no table with the series {CONSENTS_SERIES} (new homes consented) in {raw_dir}")
        out = DatedRows()
        for d, v in homes.items():
            out.add("iso3", "NZL", "nz_homes_consented", d, v, freq="M")
        for d, v in yoy(homes, "M").items():
            out.add("iso3", "NZL", "m_permits_yoy", d, v, freq="M")
        self.listed_indicators = [
            indicator("nz_homes_consented", "New homes consented (NZ)", "New dwellings given building consent in the month: houses, "
                      "townhouses, flats, apartments and retirement village units; not seasonally adjusted. Stats NZ.", "homes",
                      "economy", self.source_id, CONSENTS_SERIES, decimals=0, bounds=(0, 1e5), frequency="M"),
            figure("m_permits_yoy", self.source_id, f"{CONSENTS_SERIES} (on a year ago)")]
        return out.stage(con, self.source_id, vintage)


# ------------------------------------------------------------------------------- World Bank WGI
WB = "https://api.worldbank.org/v2/"
WGI = {"wgi_corruption": ("CC.EST", "GOV_WGI_CC.EST"), "wgi_effectiveness": ("GE.EST", "GOV_WGI_GE.EST"),
       "wgi_stability": ("PV.EST", "GOV_WGI_PV.EST"), "wgi_regulatory": ("RQ.EST", "GOV_WGI_RQ.EST"),
       "wgi_rule_of_law": ("RL.EST", "GOV_WGI_RL.EST"), "wgi_voice": ("VA.EST", "GOV_WGI_VA.EST")}


def wgi_url(series: str) -> str:
    return f"{WB}country/all/indicator/{series}?source=3&format=json&per_page=20000&date=1996:{date.today().year}"


class WBWGI(Connector):
    source_id = "wb_wgi"
    switch = "econ_more_fetch"
    fetch_every_days = 30

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        ok = []
        for fid, codes in WGI.items():
            for s in codes:
                try:
                    dest = raw_dir / f"{fid}.json"
                    self.get(wgi_url(s), dest, cached=False)
                    page = json.loads(dest.read_text(encoding="utf-8"))
                    if isinstance(page, list) and len(page) > 1 and page[1]:
                        ok.append(s)
                        break
                except (ConnectorError, ValueError) as exc:
                    log.info("wb_wgi: %s (%s)", s, exc)
        if not ok:
            raise ConnectorError("wb_wgi: no governance indicator could be downloaded")
        return f"{WB} source 3 ({len(ok)} series)"

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        out, found = DatedRows(), []
        for fid in WGI:
            p = raw_dir / f"{fid}.json"
            if not p.exists():
                continue
            try:
                page = json.loads(p.read_text(encoding="utf-8"))
            except ValueError:
                continue
            for r in (page[1] if isinstance(page, list) and len(page) > 1 and isinstance(page[1], list) else []):
                iso = (r.get("countryiso3code") or "").upper()
                y, v = str(r.get("date") or ""), num(r.get("value"))
                if iso and re.fullmatch(r"\d{4}", y) and v is not None and entity_for("iso3", iso):
                    out.add("iso3", iso, fid, date(int(y), 1, 1), v, freq="A")
            found.append(fid)
        if not len(out):
            raise ConnectorError(f"wb_wgi: no values read from {raw_dir}")
        self.listed_indicators = listed(self.source_id, found, "WGI")
        return out.stage(con, self.source_id, vintage)


# ------------------------------------------------------------------------------- Tax Foundation
TAXF = "https://raw.githubusercontent.com/TaxFoundation/worldwide-corporate-tax-rates/master/final_data/final_data_long.csv"


class TaxFoundation(Connector):
    source_id = "tax_foundation"
    switch = "econ_more_fetch"
    fetch_every_days = 60

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        self.get(TAXF, raw_dir / "corporate_tax_rates.csv")
        return TAXF

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        out = DatedRows()
        for f in sorted(raw_dir.glob("*.csv")):
            for r in read_csv(f):
                iso, y, v = (r.get("iso_3") or "").strip().upper(), str(r.get("year") or "").strip(), num(r.get("rate"))
                if iso and re.fullmatch(r"\d{4}", y) and v is not None and entity_for("iso3", iso):
                    out.add("iso3", iso, "corp_tax_rate", date(int(y), 1, 1), v, freq="A")
        if not len(out):
            raise ConnectorError(f"tax_foundation: no rates read from {raw_dir}")
        self.listed_indicators = listed(self.source_id, ["corp_tax_rate"], "final_data_long")
        return out.stage(con, self.source_id, vintage)


# ------------------------------------------------------------------------------- credit ratings
RATINGS_URL = "https://en.wikipedia.org/api/rest_v1/page/html/List_of_countries_by_credit_rating"
SP_SCALE = ["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB", "BB-", "B+", "B", "B-",
            "CCC+", "CCC", "CCC-", "CC", "C", "SD", "RD", "D"]
MOODYS_SCALE = ["AAA", "AA1", "AA2", "AA3", "A1", "A2", "A3", "BAA1", "BAA2", "BAA3", "BA1", "BA2", "BA3", "B1", "B2", "B3",
                "CAA1", "CAA2", "CAA3", "CA", "C"]
AGENCIES = {"sp": ("standard", "s&p"), "fitch": ("fitch",), "moodys": ("moody",)}


def rating_score(text: str) -> int | None:
    """AAA / Aaa = 22, AA+ / Aa1 = 21 ... BBB- / Baa3 = 13 ... SD, RD, D = 1."""
    t = re.sub(r"\s+", "", (text or "")).replace("−", "-").replace("–", "-").upper()
    t = re.sub(r"\(.*?\)|\[.*?\]|\*", "", t)
    if not t:
        return None
    if t in ("SD", "RD", "D", "SD/RD"):
        return 1
    if t in SP_SCALE[:21]:
        return 22 - SP_SCALE.index(t)
    if t in MOODYS_SCALE:
        return 22 - MOODYS_SCALE.index(t)
    return None


def score_letters(score: int, agency: str = "sp") -> str:
    scale = MOODYS_SCALE if agency == "moodys" else SP_SCALE
    i = 22 - int(score)
    return scale[i] if 0 <= i < len(scale) else ""


OUTLOOK = {"positive": 1, "stable": 0, "negative": -1, "developing": 0, "evolving": 0}


class _Tables(HTMLParser):
    """Each wikitable's rows as text cells, with the heading above it (style blocks dropped)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.heading = ""
        self.tables: list[tuple[str, list[list[str]]]] = []
        self._in_h = 0
        self._h = ""
        self._depth = 0
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("style", "script", "sup"):
            self._skip += 1
        elif tag in ("h2", "h3"):
            self._in_h, self._h = 1, ""
        elif tag == "table" and "wikitable" in (a.get("class") or ""):
            self._depth = 1
            self.tables.append((self.heading, []))
        elif tag == "table" and self._depth:
            self._depth += 1
        elif tag == "tr" and self._depth == 1:
            self._row = []
        elif tag in ("td", "th") and self._row is not None and self._depth == 1:
            self._cell = []

    def handle_endtag(self, tag):
        if tag in ("style", "script", "sup") and self._skip:
            self._skip -= 1
        elif tag in ("h2", "h3") and self._in_h:
            self._in_h, self.heading = 0, self._h.strip()
        elif tag == "table" and self._depth:
            self._depth -= 1
        elif tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(re.sub(r"\s+", " ", "".join(self._cell)).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None and self._depth == 1:
            if self._row:
                self.tables[-1][1].append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._skip:
            return
        if self._in_h:
            self._h += data
        if self._cell is not None:
            self._cell.append(data)


def ratings_rows(html: str) -> list[tuple[str, str, int, int | None, date | None]]:
    """(entity, agency, score, outlook, date) from the Wikipedia page's tables."""
    from worldmodel_data.connectors.cities import country_by_name

    p = _Tables()
    p.feed(html)
    out = []
    for heading, rows in p.tables:
        h = heading.lower()
        agency = next((k for k, words in AGENCIES.items() if any(w in h for w in words)), None)
        if not agency or not rows:
            continue
        head = [c.lower() for c in rows[0]]
        ci = next((i for i, c in enumerate(head) if "country" in c), 0)
        ri = next((i for i, c in enumerate(head) if "rating" in c), 1)
        oi = next((i for i, c in enumerate(head) if "outlook" in c), None)
        di = next((i for i, c in enumerate(head) if "date" in c), None)
        for r in rows[1:]:
            if len(r) <= max(ci, ri):
                continue
            ent = country_by_name(re.sub(r"\[.*?\]", "", r[ci]).strip())
            sc = rating_score(r[ri])
            if not ent or sc is None:
                continue
            ol = OUTLOOK.get((r[oi] if oi is not None and oi < len(r) else "").strip().lower().split(" ")[0])
            d = None
            if di is not None and di < len(r):
                try:
                    d = datetime.strptime(re.sub(r"\[.*?\]", "", r[di]).strip(), "%d %B %Y").date()
                except ValueError:
                    d = None
            out.append((ent, agency, sc, ol, d))
    return out


class CreditRatings(Connector):
    source_id = "credit_ratings"
    switch = "econ_more_fetch"
    fetch_every_days = 30

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m-%d")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        self.get(RATINGS_URL, raw_dir / "ratings.html")
        return RATINGS_URL

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        out = DatedRows()
        fetched = parse_day(release) or date.today()
        for f in sorted(raw_dir.glob("*.htm*")):
            for ent, agency, sc, ol, d in ratings_rows(f.read_text(encoding="utf-8", errors="replace")):
                day = d or fetched
                out.add("iso3", ent, f"credit_rating_{agency}", day, sc, freq="D")
                if ol is not None:
                    out.add("iso3", ent, f"credit_outlook_{agency}", day, ol, freq="D")
        if not len(out):
            raise ConnectorError(f"credit_ratings: no ratings read from {raw_dir}; has the page's layout changed?")
        self.listed_indicators = listed(self.source_id, [f for f in FIGS if f.startswith("credit_")], "Wikipedia")
        return out.stage(con, self.source_id, vintage)


# ------------------------------------------------------------------------------- TI CPI (by hand)
def ti_cpi_rows(rows: list[list]) -> list[tuple[str, int, float | None, float | None]]:
    """(iso3, year, score, rank) from the CPI results sheet: a header row with ISO3 and 'CPI score
    YYYY' (or 'Score') and 'Rank' columns; one file per year, or the historical file with several."""
    out = []
    hi = next((i for i, r in enumerate(rows[:30]) if any(str(c or "").strip().upper() == "ISO3" for c in r)), None)
    if hi is None:
        return out
    head = [str(c or "").strip() for c in rows[hi]]
    iso_i = next(i for i, c in enumerate(head) if c.upper() == "ISO3")
    yi = next((i for i, c in enumerate(head) if c.lower() == "year"), None)
    scores = [(i, int(m.group(1)) if (m := re.search(r"(\d{4})", c)) else None) for i, c in enumerate(head)
              if re.search(r"cpi score|^score", c, re.I)]
    ranks = [(i, int(m.group(1)) if (m := re.search(r"(\d{4})", c)) else None) for i, c in enumerate(head)
             if re.search(r"^rank", c, re.I)]
    title_year = None
    for r in rows[:hi]:
        if m := re.search(r"(20\d\d)", " ".join(str(c or "") for c in r)):
            title_year = int(m.group(1))
            break
    for r in rows[hi + 1:]:
        iso = str(r[iso_i] or "").strip().upper() if iso_i < len(r) else ""
        if not entity_for("iso3", iso):
            continue
        row_year = int(num(r[yi])) if yi is not None and yi < len(r) and num(r[yi]) else None
        for i, y in scores:
            yr = y or row_year or title_year
            rk = next((num(r[j]) for j, ry in ranks if (ry or row_year or title_year) == yr and j < len(r)), None)
            if yr and i < len(r) and num(r[i]) is not None:
                out.append((iso, yr, num(r[i]), rk))
    return out


class TICPI(Connector):
    source_id = "ti_cpi"
    manual = True

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        raise ConnectorError("ti_cpi: saved by hand (get.bat opens Transparency International's CPI page)")

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        from worldmodel_data.connectors.tabular import xlsx_rows, xlsx_sheet_names

        out = DatedRows()
        for f in sorted(raw_dir.iterdir()):
            sheets: list[list[list]] = []
            if f.suffix.lower() in (".xlsx", ".xlsm"):
                sheets = [xlsx_rows(f, s) for s in xlsx_sheet_names(f)]
            elif f.suffix.lower() == ".csv":
                with f.open(encoding="utf-8-sig", newline="") as fh:
                    sheets = [list(csv.reader(fh))]
            for rows in sheets:
                for iso, y, sc, rk in ti_cpi_rows(rows):
                    out.add("iso3", iso, "ti_cpi_score", date(y, 1, 1), sc, freq="A")
                    if rk is not None:
                        out.add("iso3", iso, "ti_cpi_rank", date(y, 1, 1), rk, freq="A")
        if not len(out):
            raise ConnectorError(f"ti_cpi: no scores read from {raw_dir}; is it the CPI results file (with an ISO3 column)?")
        self.listed_indicators = listed(self.source_id, ["ti_cpi_score", "ti_cpi_rank"], "CPI")
        return out.stage(con, self.source_id, vintage)


# ------------------------------------------------------------------------------- ILOSTAT quarterly
ILO_Q = {"UNE_TUNE_SEX_AGE_NB_Q": ("m_unemployed", 1000.0, "AGE_YTHADULT_YGE15"),
         "EMP_TEMP_SEX_AGE_NB_Q": ("m_employed", 1000.0, "AGE_YTHADULT_YGE15"),
         "UNE_DEAP_SEX_AGE_RT_Q": ("m_unemployment", 1.0, "AGE_YTHADULT_YGE15"),
         "EAP_DWAP_SEX_AGE_RT_Q": ("m_participation_ilo", 1.0, "AGE_YTHADULT_YGE15"),
         "EMP_DWAP_SEX_AGE_RT_Q": ("m_emp_rate_ilo", 1.0, "AGE_YTHADULT_YGE15")}
ILO_YOUTH = "AGE_YTHADULT_Y15-24"


class ILOQuarterly(Connector):
    source_id = "ilostat_quarterly"
    switch = "econ_more_fetch"
    fetch_every_days = 30
    stage_version = 2  # 2: one value per country and quarter (ILOSTAT's best_source), not one per survey

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        from worldmodel_data.connectors.cities import ILO_URLS

        ok = []
        for sid in ILO_Q:
            for pattern in ILO_URLS:
                url = pattern.format(id=sid)
                try:
                    self.get(url, raw_dir / (f"{sid}.rds" if url.endswith(".rds") else f"{sid}.csv.gz"), timeout=300)
                    ok.append(sid)
                    break
                except ConnectorError as exc:
                    log.info("ilostat_quarterly: %s (%s)", url, exc)
        if not ok:
            raise ConnectorError("ilostat_quarterly: no ILOSTAT quarterly file could be downloaded")
        return f"ILOSTAT bulk ({len(ok)} indicators)"

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        from worldmodel_data.connectors.cities import _ilo_rows

        # Where a country has two surveys for the same quarter (a new labour force survey beside the
        # old one), ILOSTAT's bulk file holds both and marks the one it prefers with best_source = 1.
        # Only that one is kept; without the mark the first value read wins.
        vals: dict[tuple[str, str, date, str], float] = {}
        for f in sorted(raw_dir.iterdir()):
            sid = next((s for s in ILO_Q if f.name.upper().startswith(s)), None)
            if not sid:
                continue
            fid, scale, age = ILO_Q[sid]
            for r in _ilo_rows(f):
                if str(r.get("sex", "")) not in ("SEX_T", ""):
                    continue
                if str(r.get("best_source", "") or "").strip().lower() in ("0", "0.0", "false"):
                    continue
                cl = str(r.get("classif1", "") or "")
                target = fid if cl in (age, "") else ("m_youth_unemployment" if cl == ILO_YOUTH and sid.startswith("UNE_DEAP")
                                                     else None)
                area = str(r.get("ref_area", "") or "").strip().upper()
                ps = period_start(str(r.get("time", "")))
                v = num(r.get("obs_value"))
                if not target or not ps or v is None or not entity_for("iso3", area):
                    continue
                vals.setdefault((area, target, ps[0], ps[1]), v * scale)
        out, found = DatedRows(), set()
        for (area, target, d, freq), v in vals.items():
            out.add("iso3", area, target, d, v, freq=freq)
            found.add(target)
        if not found:
            raise ConnectorError(f"ilostat_quarterly: nothing read from {raw_dir}")
        ids = [i for i in ("m_employed", "m_unemployed", "m_youth_unemployment") if i in found]
        lst = listed(self.source_id, ids, "ILOSTAT")
        if "m_unemployment" in found:
            lst.append(indicator("m_unemployment", "Unemployment rate, monthly", "People looking for work as a share of the "
                                 "labour force (quarterly from ILOSTAT where the OECD and World Bank have no figure).", "%",
                                 "economy", self.source_id, "UNE_DEAP_SEX_AGE_RT_Q", decimals=1, bounds=(0, 80), frequency="M"))
        for fid, name in (("m_participation_ilo", "Labour force participation (15+, quarterly)"),
                          ("m_emp_rate_ilo", "Employment-to-population ratio (15+, quarterly)")):
            if fid in found:
                lst.append(indicator(fid, name, "Share of people aged 15 and over " + (
                    "working or looking for work." if "participation" in fid else "in work.") + " ILOSTAT.", "%", "economy",
                    self.source_id, fid, decimals=1, bounds=(0, 100), frequency="M", default_on=False))
        self.listed_indicators = lst
        return out.stage(con, self.source_id, vintage)


# ------------------------------------------------------------------------------- MBIE fuel prices
MBIE_FUEL = "https://www.mbie.govt.nz/assets/Data-Files/Energy/Weekly-fuel-price-monitoring/weekly-table.csv"
MBIE_KINDS = (("premium", "nz_premium_price"), ("diesel", "nz_diesel_price"), ("regular", "nz_petrol_price"),
              ("91", "nz_petrol_price"), ("petrol", "nz_petrol_price"))


def mbie_fuel_rows(data: list[dict]) -> list[tuple[str, date, float]]:
    """(indicator, week, cents a litre): the retail (pump) price rows of MBIE's weekly table."""
    out = []
    if not data:
        return out
    h = list(data[0].keys())
    fc = next((c for c in h if key(c) in ("fuel", "fueltype", "product")), None)
    vc = next((c for c in h if key(c) == "variable"), None)
    dc = next((c for want in ("date", "weekending", "weekend") for c in h if key(c) == want), None)
    valc = next((c for c in h if key(c) == "value"), None)
    if not (fc and dc and valc):
        return out
    for r in data:
        var = str(r.get(vc, "") if vc else "").lower()
        if vc and not ("retail" in var or "pump" in var) or "discount" in var or "importer" in var:
            continue
        fuel = str(r[fc]).lower()
        ind = next((i for k, i in MBIE_KINDS if k in fuel), None)
        d = parse_day(r[dc]) or (datetime.strptime(r[dc].strip(), "%d/%m/%Y").date() if re.fullmatch(r"\d\d?/\d\d?/\d{4}",
                                                                                                        str(r[dc]).strip()) else None)
        v = num(r[valc])
        if ind and d and v is not None:
            out.append((ind, d, v))
    return out


class MBIEFuel(Connector):
    source_id = "mbie_fuel"
    switch = "econ_more_fetch"
    fetch_every_days = 7

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m-%d")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        self.get(MBIE_FUEL, raw_dir / "weekly-table.csv")
        return MBIE_FUEL

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        out = DatedRows()
        seen: dict[tuple[str, date], list[float]] = defaultdict(list)
        for f in sorted(raw_dir.glob("*.csv")):
            for ind, d, v in mbie_fuel_rows(read_csv(f)):
                seen[(ind, d)].append(v)
        for (ind, d), vs in seen.items():
            out.add("iso3", "NZL", ind, d, sum(vs) / len(vs), freq="D")  # weekly, kept by day
        if not len(out):
            raise ConnectorError(f"mbie_fuel: no pump prices read from {raw_dir}; has MBIE's weekly table changed?")
        self.listed_indicators = listed(self.source_id, sorted({k[0] for k in seen}), "weekly-table")
        return out.stage(con, self.source_id, vintage)
