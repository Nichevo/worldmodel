"""Regional field signals: a dozen sample fields per farming region rolled into one line, checked
against rain and soil moisture, plus built-up land against homes consented in NZ growth areas.

The regions: New Zealand's ten farming regions and the world's big grain, oilseed, rice, cane, tree-crop and
pasture regions (132 in all; the fourteen "core" ones, NZ's ten and four big overseas ones, are always read,
the rest while the setting watch_regions_world is on).

Sample fields are picked once per region from the yearly 10 m land cover maps (Esri, Impact
Observatory and Microsoft): squares that were crops or grassland in every year since 2017, with no
built-up land or water close by. Their greenness comes from Sentinel-2 through Planetary Computer,
read the same way as Field watch (fieldwatch.py), but thinner: one picture per ten days this year
and one per fifteen days in the three years before.

Rain and soil moisture come from Open-Meteo's historical weather service (ERA5 reanalysis, no
key): the last 60 days of rain against the same 60 days in 1991-2020, and the topsoil moisture of
the last two weeks against the same weeks since 2015.

Homes consented come from Stats NZ's monthly "Building consents issued" CSV download (no key),
new dwelling units per territorial authority; built-up land from the yearly maps in a box around
each district's main growth area.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import re
import threading
import time
import zipfile
from datetime import UTC, date, datetime, timedelta
from bisect import bisect_left, bisect_right
from functools import lru_cache
from pathlib import Path
from statistics import median
from typing import Callable

from worldmodel_contract import local
from worldmodel_contract.spotting import KINDS

from worldmodel_api import quiet
from worldmodel_api import fieldwatch

log = logging.getLogger(__name__)

UA = {"User-Agent": "worldmodel (personal research tool)"}
ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
FORECAST = "https://api.open-meteo.com/v1/forecast"
SEASONAL = "https://seasonal-api.open-meteo.com/v1/seasonal"
OUTLOOK_EVERY = 86400     # the weather outlook is asked again once a day
STATSNZ_RELEASE = "https://www.stats.govt.nz/information-releases/building-consents-issued-{month}-{year}/"
STATSNZ_SITE = "https://www.stats.govt.nz"
SAMPLES = 20              # sample fields per region (setting region_samples, 8 to 40)
SAMPLES_RANGE = (8, 40)
PICK_RULES = 2            # bumped when the picking rules change: regions short of fields try every place again
FARM_SHARE = 0.8          # a sample square must be at least this much crops or grassland in every yearly map
NEAR_BAD = 0.03           # and its surroundings at most this much built-up or water in any year
PER_TILE = 3              # sample squares one map square (about 4 km) may give
LAND_CHECK_DAYS = 30      # each sample field's land use is looked at again this often (new yearly maps)
STILL_FARM = 0.6          # below this share of crops or grassland in the newest map, the field is swapped
SAMPLE_METRES = 200       # each sample is a square this wide
THIS_BIN, PAST_BIN = 10, 15
CHECK_DAYS = 7            # sample fields are read again after this many days (setting region_check_days)
CHECK_DAYS_RANGE = (5, 30)
BACKLOG_STRETCH = 2.0     # while fields wait for their first reading, re-reads wait up to this many times longer
SPREAD_HOURS = 24         # each field's own fixed extra wait (0 to this), so re-reads stay spread over the week
FIELDS_MINUTES = 40       # each round reads sample fields for at most this long, then lets the rest wait for the next round
PREP_MINUTES = 15         # ... after at most this long checking land use and picking sample fields (not counted in the above)
READ_WORKERS = 3          # pictures read at a time for one field (Planetary Computer)
FIRST_EVERY = 20 * 60     # while fields wait for their first reading, a round this often at idle moments (setting region_fill_daytime)
ROUND_EVERY = 2 * 3600    # a round starts this often while the app runs
RECENT_DAYS = 45          # the verdict looks at this many days back
OFF_DIFF = 0.15           # a field this far from its usual greenness counts as off
OFF_SEASON = 0.3          # usual greenness under this: off season, not judged
RAIN_DAYS, SOIL_DAYS = 60, 14
AHEAD_STEPS = 6           # greenness ahead: six ten-day steps (about two months)
GAP_HALF_DAYS = 30        # the gap to usual is taken to halve every this many days (a rough rule, said so on the page)
NORMAL_YEARS = (1991, 2020)
SOIL_FROM = 2015
WEATHER_EVERY = 6 * 86400
# Open-Meteo's free service allows 10,000 calls a day and counts a long request as many calls (one per two weeks of
# days asked, per ten variables), so 30 years of daily rain costs about 780. The regions keep their own daily
# allowance (setting region_weather_budget) and stop for the day at the first "too many requests". A new region asks
# for the years since 2015 first (about 310 calls: enough for a rain check against those years), and for 1991-2014
# (about 630 more) once every region has that, so 132 regions get a rain check in days rather than a month.
OM_BUDGET = 4000
OM_FILE = "openmeteo-use.json"
ATTRIBUTION = ("Greenness: Copernicus Sentinel-2 via Planetary Computer; sample fields picked from Esri/Impact Observatory 10 m land cover; "
               "rain and soil moisture: Open-Meteo (ERA5, Copernicus Climate Change Service)")

Post = Callable[[str, dict, "dict | None"], object]
Get = Callable[[str, "dict | None"], object]

# id, name, country, box [west, south, east, north], weather point (lon, lat), group (heading on the tab),
# grows (what most of the land is used for, in plain words). "core": NZ's ten and four overseas, always read; the rest
# are the world's other big farming regions, read while the setting watch_regions_world is on.
# Boxes sit over the most farmed part of each region so the sample picker finds fields quickly.
REGIONS: list[dict] = [
    {"id": "northland", "name": "Northland", "country": "NZL", "box": [173.3, -36.3, 174.4, -35.1], "point": [173.9, -35.7], "group": "New Zealand", "grows": "Dairy and beef pasture", "core": True},
    {"id": "waikato", "name": "Waikato", "country": "NZL", "box": [175.0, -38.3, 175.9, -37.3], "point": [175.45, -37.85], "group": "New Zealand", "grows": "Dairy pasture", "core": True},
    {"id": "taranaki", "name": "Taranaki", "country": "NZL", "box": [173.9, -39.7, 174.7, -39.1], "point": [174.25, -39.45], "group": "New Zealand", "grows": "Dairy pasture", "core": True},
    {"id": "manawatu", "name": "Manawatū-Whanganui", "country": "NZL", "box": [175.2, -40.5, 176.0, -39.8], "point": [175.6, -40.25], "group": "New Zealand", "grows": "Dairy, sheep and beef pasture", "core": True},
    {"id": "hawkes_bay", "name": "Hawke's Bay", "country": "NZL", "box": [176.4, -40.0, 177.1, -39.3], "point": [176.8, -39.65], "group": "New Zealand", "grows": "Orchards, vines, sheep and beef", "core": True},
    {"id": "canterbury", "name": "Canterbury", "country": "NZL", "box": [171.4, -44.2, 172.6, -43.2], "point": [172.0, -43.7], "group": "New Zealand", "grows": "Dairy, grain and sheep (much of it irrigated)", "core": True},
    {"id": "otago", "name": "Otago", "country": "NZL", "box": [169.8, -46.3, 170.9, -45.0], "point": [170.3, -45.8], "group": "New Zealand", "grows": "Sheep and dairy pasture", "core": True},
    {"id": "southland", "name": "Southland", "country": "NZL", "box": [167.9, -46.5, 169.3, -45.9], "point": [168.5, -46.2], "group": "New Zealand", "grows": "Dairy and sheep pasture", "core": True},
    {"id": "murray_darling", "name": "Murray-Darling", "country": "AUS", "box": [144.0, -36.5, 148.5, -33.0], "point": [146.0, -34.8], "group": "Australia", "grows": "Wheat, rice, cotton and sheep", "core": True},
    {"id": "wa_wheatbelt", "name": "WA Wheatbelt", "country": "AUS", "box": [116.3, -33.0, 118.8, -30.5], "point": [117.5, -31.7], "group": "Australia", "grows": "Wheat, barley and canola (rain-fed)"},
    {"id": "darling_downs", "name": "Darling Downs", "country": "AUS", "box": [150.6, -28.4, 152.0, -26.9], "point": [151.3, -27.6], "group": "Australia", "grows": "Sorghum, wheat, cotton and cattle"},
    {"id": "us_corn_belt", "name": "US Corn Belt", "country": "USA", "box": [-95.5, 40.5, -88.0, 43.0], "point": [-92.0, 41.8], "group": "North America", "grows": "Maize and soybeans", "core": True},
    {"id": "us_wheat_plains", "name": "US wheat plains (Kansas)", "country": "USA", "box": [-100.5, 37.5, -96.8, 39.8], "point": [-98.6, 38.6], "group": "North America", "grows": "Winter wheat and sorghum"},
    {"id": "central_valley", "name": "California Central Valley", "country": "USA", "box": [-120.9, 35.9, -119.3, 37.5], "point": [-120.0, 36.7], "group": "North America", "grows": "Nuts, fruit, vegetables and dairy (irrigated)"},
    {"id": "canada_prairies", "name": "Canadian Prairies", "country": "CAN", "box": [-108.0, 50.0, -103.0, 52.5], "point": [-105.5, 51.2], "group": "North America", "grows": "Wheat, canola and lentils"},
    {"id": "mato_grosso", "name": "Mato Grosso", "country": "BRA", "box": [-57.0, -14.0, -54.5, -12.0], "point": [-55.7, -13.0], "group": "Latin America", "grows": "Soybeans, then maize and cotton"},
    {"id": "parana", "name": "Paraná (southern Brazil)", "country": "BRA", "box": [-53.5, -25.3, -50.5, -23.2], "point": [-52.0, -24.3], "group": "Latin America", "grows": "Soybeans, maize and wheat"},
    {"id": "pampas", "name": "Argentine Pampas", "country": "ARG", "box": [-62.5, -35.5, -59.0, -32.5], "point": [-60.8, -34.0], "group": "Latin America", "grows": "Soybeans, maize, wheat and cattle"},
    {"id": "paris_basin", "name": "Paris Basin (France)", "country": "FRA", "box": [0.8, 47.8, 3.0, 49.3], "point": [1.9, 48.5], "group": "Europe and the Black Sea", "grows": "Wheat, barley and rapeseed"},
    {"id": "east_anglia", "name": "East Anglia (England)", "country": "GBR", "box": [0.0, 52.0, 1.6, 53.0], "point": [0.8, 52.5], "group": "Europe and the Black Sea", "grows": "Wheat, barley, sugar beet and potatoes"},
    {"id": "ukraine", "name": "Ukraine grain belt", "country": "UKR", "box": [30.0, 47.0, 36.0, 50.0], "point": [33.0, 48.5], "group": "Europe and the Black Sea", "grows": "Wheat, maize and sunflower", "core": True},
    {"id": "south_russia", "name": "Southern Russia (Krasnodar, Rostov)", "country": "RUS", "box": [38.5, 45.0, 42.0, 47.5], "point": [40.2, 46.2], "group": "Europe and the Black Sea", "grows": "Wheat, sunflower and maize"},
    {"id": "north_kazakhstan", "name": "Northern Kazakhstan", "country": "KAZ", "box": [62.0, 51.5, 68.0, 54.0], "point": [65.0, 52.8], "group": "Europe and the Black Sea", "grows": "Spring wheat"},
    {"id": "punjab", "name": "Punjab (India)", "country": "IND", "box": [74.0, 29.8, 76.5, 31.8], "point": [75.3, 30.8], "group": "Asia", "grows": "Wheat, then rice (irrigated)", "core": True},
    {"id": "punjab_pk", "name": "Punjab (Pakistan)", "country": "PAK", "box": [72.0, 30.0, 74.0, 32.0], "point": [73.0, 31.0], "group": "Asia", "grows": "Wheat, rice, cotton and sugarcane (irrigated)"},
    {"id": "uttar_pradesh", "name": "Ganges plain (Uttar Pradesh)", "country": "IND", "box": [79.5, 26.0, 82.5, 28.0], "point": [81.0, 27.0], "group": "Asia", "grows": "Wheat, rice and sugarcane"},
    {"id": "north_china_plain", "name": "North China Plain", "country": "CHN", "box": [114.5, 34.8, 117.5, 37.5], "point": [116.0, 36.1], "group": "Asia", "grows": "Winter wheat, then maize"},
    {"id": "northeast_china", "name": "Northeast China (Songnen plain)", "country": "CHN", "box": [124.0, 45.5, 127.5, 47.5], "point": [125.8, 46.5], "group": "Asia", "grows": "Maize, soybeans and rice"},
    {"id": "central_thailand", "name": "Central Thailand", "country": "THA", "box": [99.8, 14.0, 100.8, 15.8], "point": [100.3, 14.9], "group": "Asia", "grows": "Rice and sugarcane"},
    {"id": "mekong_delta", "name": "Mekong Delta", "country": "VNM", "box": [105.0, 9.5, 106.4, 10.7], "point": [105.7, 10.1], "group": "Asia", "grows": "Rice (two or three crops a year)"},
    {"id": "nile_delta", "name": "Nile Delta", "country": "EGY", "box": [30.4, 30.4, 31.8, 31.2], "point": [31.1, 30.8], "group": "Africa", "grows": "Wheat, rice, clover and cotton (irrigated)"},
    {"id": "sa_maize_triangle", "name": "South African maize triangle", "country": "ZAF", "box": [26.5, -28.0, 29.5, -26.2], "point": [28.0, -27.1], "group": "Africa", "grows": "Maize and sunflower"},
    {"id": "mississippi_delta", "name": "Mississippi Delta", "country": "USA", "box": [-91.2, 33.0, -90.2, 35.0], "point": [-90.7, 34.0], "group": "North America", "grows": "Soybeans, rice, cotton and maize"},
    {"id": "red_river_valley", "name": "Red River Valley (North Dakota, Minnesota)", "country": "USA", "box": [-97.8, 46.5, -96.6, 48.5], "point": [-97.2, 47.5], "group": "North America", "grows": "Wheat, soybeans, sugar beet and maize"},
    {"id": "eastern_corn_belt", "name": "Eastern Corn Belt (Indiana, Ohio)", "country": "USA", "box": [-86.5, 39.6, -83.6, 41.4], "point": [-85.05, 40.5], "group": "North America", "grows": "Maize and soybeans"},
    {"id": "texas_high_plains", "name": "Texas High Plains", "country": "USA", "box": [-102.6, 33.0, -101.0, 34.8], "point": [-101.8, 33.9], "group": "North America", "grows": "Cotton, sorghum and wheat"},
    {"id": "palouse", "name": "Palouse (Washington, Idaho)", "country": "USA", "box": [-118.0, 46.5, -116.9, 47.3], "point": [-117.45, 46.9], "group": "North America", "grows": "Wheat, barley and lentils"},
    {"id": "nebraska_platte", "name": "Nebraska Platte valley", "country": "USA", "box": [-100.5, 40.5, -97.5, 41.3], "point": [-99.0, 40.9], "group": "North America", "grows": "Maize and soybeans (much of it watered)"},
    {"id": "bajio", "name": "Bajío (Mexico)", "country": "MEX", "box": [-101.6, 20.2, -100.2, 21.0], "point": [-100.9, 20.6], "group": "Latin America", "grows": "Sorghum, maize, wheat and vegetables"},
    {"id": "sinaloa", "name": "Sinaloa (Mexico)", "country": "MEX", "box": [-108.6, 24.8, -107.1, 25.9], "point": [-107.85, 25.35], "group": "Latin America", "grows": "Maize, vegetables and wheat (watered)"},
    {"id": "rio_grande_do_sul", "name": "Rio Grande do Sul (Brazil)", "country": "BRA", "box": [-54.5, -29.0, -52.0, -27.8], "point": [-53.25, -28.4], "group": "Latin America", "grows": "Soybeans, rice, maize and wheat"},
    {"id": "goias", "name": "Goiás (Brazil)", "country": "BRA", "box": [-51.5, -18.0, -49.5, -16.5], "point": [-50.5, -17.25], "group": "Latin America", "grows": "Soybeans, maize and sugarcane"},
    {"id": "magdeburg_borde", "name": "Magdeburg Börde (Germany)", "country": "DEU", "box": [10.8, 51.8, 12.0, 52.5], "point": [11.4, 52.15], "group": "Europe and the Black Sea", "grows": "Wheat, sugar beet and rapeseed"},
    {"id": "poland_central", "name": "Central Poland", "country": "POL", "box": [17.0, 51.6, 19.5, 52.8], "point": [18.25, 52.2], "group": "Europe and the Black Sea", "grows": "Wheat, rye, maize and potatoes"},
    {"id": "castile", "name": "Castile and León (Spain)", "country": "ESP", "box": [-5.5, 41.2, -3.6, 42.3], "point": [-4.55, 41.75], "group": "Europe and the Black Sea", "grows": "Wheat and barley"},
    {"id": "po_valley", "name": "Po Valley (Italy)", "country": "ITA", "box": [9.0, 44.8, 12.0, 45.5], "point": [10.5, 45.15], "group": "Europe and the Black Sea", "grows": "Maize, rice, wheat and dairy"},
    {"id": "danube_plain", "name": "Danube plain (Romania, Bulgaria)", "country": "ROU", "box": [24.0, 43.6, 27.5, 44.4], "point": [25.75, 44.0], "group": "Europe and the Black Sea", "grows": "Wheat, maize and sunflower"},
    {"id": "hungary_plain", "name": "Great Hungarian Plain", "country": "HUN", "box": [19.5, 46.3, 21.0, 47.3], "point": [20.25, 46.8], "group": "Europe and the Black Sea", "grows": "Maize, wheat and sunflower"},
    {"id": "denmark_jutland", "name": "Jutland (Denmark)", "country": "DNK", "box": [8.6, 55.5, 10.0, 56.6], "point": [9.3, 56.05], "group": "Europe and the Black Sea", "grows": "Barley, wheat, grass and pigs"},
    {"id": "anatolia", "name": "Central Anatolia (Turkey)", "country": "TUR", "box": [32.0, 37.6, 34.0, 39.0], "point": [33.0, 38.3], "group": "Europe and the Black Sea", "grows": "Wheat and barley"},
    {"id": "fergana", "name": "Fergana valley (Uzbekistan)", "country": "UZB", "box": [71.0, 40.3, 72.5, 41.0], "point": [71.75, 40.65], "group": "Asia", "grows": "Cotton and wheat (watered)"},
    {"id": "madhya_pradesh", "name": "Malwa plateau (Madhya Pradesh)", "country": "IND", "box": [75.5, 22.5, 77.8, 24.0], "point": [76.65, 23.25], "group": "Asia", "grows": "Soybeans, then wheat"},
    {"id": "maharashtra", "name": "Marathwada (Maharashtra)", "country": "IND", "box": [75.0, 18.5, 77.0, 20.0], "point": [76.0, 19.25], "group": "Asia", "grows": "Cotton, soybeans and sugarcane"},
    {"id": "godavari_delta", "name": "Godavari delta (Andhra Pradesh)", "country": "IND", "box": [81.4, 16.3, 82.2, 17.0], "point": [81.8, 16.65], "group": "Asia", "grows": "Rice (watered)"},
    {"id": "bangladesh", "name": "Bangladesh (north)", "country": "BGD", "box": [88.8, 24.0, 90.2, 25.3], "point": [89.5, 24.65], "group": "Asia", "grows": "Rice (two or three crops a year)"},
    {"id": "ayeyarwady", "name": "Ayeyarwady delta (Myanmar)", "country": "MMR", "box": [94.9, 16.3, 95.8, 17.6], "point": [95.35, 16.95], "group": "Asia", "grows": "Rice"},
    {"id": "central_luzon", "name": "Central Luzon (Philippines)", "country": "PHL", "box": [120.5, 15.3, 121.1, 16.0], "point": [120.8, 15.65], "group": "Asia", "grows": "Rice"},
    {"id": "java", "name": "Java north coast (Indonesia)", "country": "IDN", "box": [107.2, -6.6, 108.6, -6.1], "point": [107.9, -6.35], "group": "Asia", "grows": "Rice (watered)"},
    {"id": "yangtze_plain", "name": "Huai and Yangtze plain (Jiangsu, Anhui)", "country": "CHN", "box": [117.0, 32.2, 119.5, 33.8], "point": [118.25, 33.0], "group": "Asia", "grows": "Rice, then wheat"},
    {"id": "sichuan_basin", "name": "Sichuan basin", "country": "CHN", "box": [104.2, 29.8, 106.0, 31.0], "point": [105.1, 30.4], "group": "Asia", "grows": "Rice, rapeseed and pigs"},
    {"id": "xinjiang_cotton", "name": "Northern Xinjiang (China)", "country": "CHN", "box": [84.6, 44.0, 86.4, 44.7], "point": [85.5, 44.35], "group": "Asia", "grows": "Cotton and wheat (watered)"},
    {"id": "northern_nigeria", "name": "Northern Nigeria (Kano, Kaduna)", "country": "NGA", "box": [7.5, 11.0, 9.3, 12.5], "point": [8.4, 11.75], "group": "Africa", "grows": "Sorghum, millet, maize and groundnuts"},
    {"id": "senegal_groundnut", "name": "Groundnut basin (Senegal)", "country": "SEN", "box": [-16.5, 13.8, -15.0, 14.8], "point": [-15.75, 14.3], "group": "Africa", "grows": "Groundnuts and millet"},
    {"id": "mali_cotton", "name": "Cotton belt (Mali, Burkina Faso)", "country": "MLI", "box": [-5.8, 11.0, -3.8, 12.4], "point": [-4.8, 11.7], "group": "Africa", "grows": "Cotton, maize, sorghum and millet"},
    {"id": "ethiopia_arsi", "name": "Arsi and Bale highlands (Ethiopia)", "country": "ETH", "box": [38.8, 7.0, 40.0, 8.2], "point": [39.4, 7.6], "group": "Africa", "grows": "Wheat, barley and teff"},
    {"id": "sudan_gezira", "name": "Gezira (Sudan)", "country": "SDN", "box": [32.8, 13.6, 33.7, 14.9], "point": [33.25, 14.25], "group": "Africa", "grows": "Sorghum, cotton and wheat (watered)"},
    {"id": "kenya_uasin_gishu", "name": "Uasin Gishu (Kenya)", "country": "KEN", "box": [34.9, 0.2, 35.6, 0.9], "point": [35.25, 0.55], "group": "Africa", "grows": "Maize and wheat"},
    {"id": "zambia_central", "name": "Central Zambia", "country": "ZMB", "box": [27.6, -15.5, 28.8, -14.0], "point": [28.2, -14.75], "group": "Africa", "grows": "Maize and soybeans"},
    {"id": "morocco_chaouia", "name": "Chaouia and Saïss (Morocco)", "country": "MAR", "box": [-7.6, 32.6, -6.2, 33.5], "point": [-6.9, 33.05], "group": "Africa", "grows": "Wheat and barley (rain-fed)"},
    # added 2026-12: more of the world's farmland, from cane, cocoa, palm and coffee belts to more grain and dairy areas
    {"id": "bay_of_plenty", "name": "Bay of Plenty", "country": "NZL", "box": [176.0, -38.2, 177.0, -37.7], "point": [176.5, -37.95], "group": "New Zealand", "grows": "Kiwifruit, avocados and dairy", "core": True},
    {"id": "marlborough", "name": "Marlborough", "country": "NZL", "box": [173.6, -41.7, 174.2, -41.4], "point": [173.9, -41.55], "group": "New Zealand", "grows": "Vineyards and sheep", "core": True},
    {"id": "wimmera", "name": "Wimmera and Mallee (Victoria)", "country": "AUS", "box": [141.5, -37.0, 143.5, -35.8], "point": [142.5, -36.4], "group": "Australia", "grows": "Wheat, barley, lentils and canola"},
    {"id": "sa_yorke", "name": "Yorke Peninsula and Mid North (South Australia)", "country": "AUS", "box": [137.4, -34.6, 138.8, -33.2], "point": [138.1, -33.9], "group": "Australia", "grows": "Wheat and barley"},
    {"id": "nsw_central_west", "name": "Central West (New South Wales)", "country": "AUS", "box": [147.5, -33.5, 149.0, -31.8], "point": [148.25, -32.65], "group": "Australia", "grows": "Wheat, canola and sheep"},
    {"id": "gippsland", "name": "Gippsland (Victoria)", "country": "AUS", "box": [146.0, -38.6, 147.2, -38.0], "point": [146.6, -38.3], "group": "Australia", "grows": "Dairy pasture"},
    {"id": "burdekin", "name": "Burdekin (Queensland)", "country": "AUS", "box": [147.0, -19.9, 147.6, -19.4], "point": [147.3, -19.65], "group": "Australia", "grows": "Sugarcane (watered)"},
    {"id": "illinois", "name": "Central Illinois", "country": "USA", "box": [-90.0, 39.5, -88.0, 41.0], "point": [-89.0, 40.25], "group": "North America", "grows": "Maize and soybeans"},
    {"id": "south_dakota", "name": "Eastern South Dakota", "country": "USA", "box": [-99.5, 43.5, -97.0, 45.5], "point": [-98.25, 44.5], "group": "North America", "grows": "Maize, soybeans and wheat"},
    {"id": "montana_triangle", "name": "Golden Triangle (Montana)", "country": "USA", "box": [-112.5, 47.5, -110.5, 48.8], "point": [-111.5, 48.15], "group": "North America", "grows": "Wheat and barley (rain-fed)"},
    {"id": "oklahoma_wheat", "name": "Oklahoma wheat belt", "country": "USA", "box": [-99.5, 35.5, -97.5, 36.8], "point": [-98.5, 36.15], "group": "North America", "grows": "Winter wheat and cattle"},
    {"id": "georgia_coastal", "name": "South Georgia coastal plain", "country": "USA", "box": [-84.6, 31.0, -83.2, 32.0], "point": [-83.9, 31.5], "group": "North America", "grows": "Cotton, peanuts and maize"},
    {"id": "wisconsin", "name": "Southern Wisconsin", "country": "USA", "box": [-90.5, 43.0, -88.5, 44.5], "point": [-89.5, 43.75], "group": "North America", "grows": "Dairy, maize and soybeans"},
    {"id": "idaho_snake", "name": "Snake River plain (Idaho)", "country": "USA", "box": [-115.5, 42.5, -113.0, 43.2], "point": [-114.25, 42.85], "group": "North America", "grows": "Potatoes, wheat, sugar beet and dairy (watered)"},
    {"id": "ontario", "name": "Southwest Ontario", "country": "CAN", "box": [-82.5, 42.2, -80.5, 43.3], "point": [-81.5, 42.75], "group": "North America", "grows": "Maize, soybeans and wheat"},
    {"id": "alberta", "name": "Central Alberta", "country": "CAN", "box": [-114.0, 51.5, -111.5, 53.0], "point": [-112.75, 52.25], "group": "North America", "grows": "Canola, wheat, barley and cattle"},
    {"id": "manitoba", "name": "Southern Manitoba", "country": "CAN", "box": [-100.5, 49.2, -97.5, 50.5], "point": [-99.0, 49.85], "group": "North America", "grows": "Wheat, canola and soybeans"},
    {"id": "mato_grosso_do_sul", "name": "Mato Grosso do Sul (Brazil)", "country": "BRA", "box": [-56.0, -22.5, -53.5, -20.5], "point": [-54.75, -21.5], "group": "Latin America", "grows": "Soybeans, maize, sugarcane and cattle"},
    {"id": "matopiba", "name": "Western Bahia (Matopiba, Brazil)", "country": "BRA", "box": [-46.5, -13.0, -45.0, -11.5], "point": [-45.75, -12.25], "group": "Latin America", "grows": "Soybeans, cotton and maize"},
    {"id": "sao_paulo", "name": "São Paulo cane belt (Brazil)", "country": "BRA", "box": [-49.5, -22.0, -47.5, -20.5], "point": [-48.5, -21.25], "group": "Latin America", "grows": "Sugarcane and oranges"},
    {"id": "minas_coffee", "name": "South Minas Gerais (Brazil)", "country": "BRA", "box": [-46.5, -22.0, -45.0, -21.0], "point": [-45.75, -21.5], "group": "Latin America", "grows": "Coffee and dairy"},
    {"id": "cordoba_ar", "name": "Córdoba (Argentina)", "country": "ARG", "box": [-64.5, -34.0, -62.5, -31.5], "point": [-63.5, -32.75], "group": "Latin America", "grows": "Soybeans, maize and peanuts"},
    {"id": "uruguay", "name": "Western Uruguay", "country": "URY", "box": [-58.3, -34.2, -56.5, -32.5], "point": [-57.4, -33.35], "group": "Latin America", "grows": "Soybeans, rice, beef and dairy"},
    {"id": "paraguay_east", "name": "Eastern Paraguay", "country": "PRY", "box": [-55.8, -26.5, -54.7, -24.5], "point": [-55.25, -25.5], "group": "Latin America", "grows": "Soybeans and maize"},
    {"id": "santa_cruz_bo", "name": "Santa Cruz lowlands (Bolivia)", "country": "BOL", "box": [-63.5, -17.8, -62.0, -16.5], "point": [-62.75, -17.15], "group": "Latin America", "grows": "Soybeans, sugarcane and cattle"},
    {"id": "colombia_coffee", "name": "Coffee axis (Colombia)", "country": "COL", "box": [-76.0, 4.5, -75.4, 5.6], "point": [-75.7, 5.05], "group": "Latin America", "grows": "Coffee"},
    {"id": "chile_central", "name": "Central Valley (Chile)", "country": "CHL", "box": [-71.3, -35.0, -70.7, -33.8], "point": [-71.0, -34.4], "group": "Latin America", "grows": "Fruit and vineyards (watered)"},
    {"id": "aquitaine", "name": "Southwest France (Aquitaine)", "country": "FRA", "box": [-1.0, 43.5, 0.5, 44.5], "point": [-0.25, 44.0], "group": "Europe and the Black Sea", "grows": "Maize, vineyards and ducks"},
    {"id": "netherlands", "name": "Northern Netherlands", "country": "NLD", "box": [5.5, 52.5, 7.0, 53.3], "point": [6.25, 52.9], "group": "Europe and the Black Sea", "grows": "Dairy, potatoes and sugar beet"},
    {"id": "ireland_south", "name": "Munster (Ireland)", "country": "IRL", "box": [-9.0, 52.0, -7.5, 52.8], "point": [-8.25, 52.4], "group": "Europe and the Black Sea", "grows": "Dairy and beef pasture"},
    {"id": "moravia", "name": "South Moravia (Czechia)", "country": "CZE", "box": [16.5, 49.0, 17.5, 49.6], "point": [17.0, 49.3], "group": "Europe and the Black Sea", "grows": "Wheat, maize, rapeseed and vines"},
    {"id": "vojvodina", "name": "Vojvodina (Serbia)", "country": "SRB", "box": [19.2, 45.0, 20.8, 45.9], "point": [20.0, 45.45], "group": "Europe and the Black Sea", "grows": "Maize, wheat, sunflower and soybeans"},
    {"id": "black_earth", "name": "Central Black Earth (Voronezh, Kursk)", "country": "RUS", "box": [36.0, 51.0, 40.5, 52.5], "point": [38.25, 51.75], "group": "Europe and the Black Sea", "grows": "Wheat, sugar beet, sunflower and soybeans"},
    {"id": "volga", "name": "Volga (Saratov)", "country": "RUS", "box": [45.0, 51.0, 48.0, 52.5], "point": [46.5, 51.75], "group": "Europe and the Black Sea", "grows": "Wheat and sunflower"},
    {"id": "altai", "name": "Altai Krai (Siberia)", "country": "RUS", "box": [80.0, 51.5, 83.5, 53.0], "point": [81.75, 52.25], "group": "Europe and the Black Sea", "grows": "Spring wheat"},
    {"id": "ukraine_west", "name": "Western Ukraine (Podillia)", "country": "UKR", "box": [24.5, 48.5, 27.5, 50.0], "point": [26.0, 49.25], "group": "Europe and the Black Sea", "grows": "Maize, wheat, soybeans and rapeseed"},
    {"id": "thessaly", "name": "Thessaly (Greece)", "country": "GRC", "box": [21.8, 39.3, 22.8, 39.8], "point": [22.3, 39.55], "group": "Europe and the Black Sea", "grows": "Cotton and wheat"},
    {"id": "andalusia", "name": "Andalusia olive belt (Spain)", "country": "ESP", "box": [-4.6, 37.4, -3.0, 38.1], "point": [-3.8, 37.75], "group": "Europe and the Black Sea", "grows": "Olives and wheat"},
    {"id": "bihar", "name": "Bihar (India)", "country": "IND", "box": [84.5, 25.5, 86.5, 26.5], "point": [85.5, 26.0], "group": "Asia", "grows": "Rice, wheat and maize"},
    {"id": "west_bengal", "name": "West Bengal (India)", "country": "IND", "box": [87.5, 22.5, 88.8, 23.8], "point": [88.15, 23.15], "group": "Asia", "grows": "Rice and jute"},
    {"id": "gujarat", "name": "Saurashtra (Gujarat, India)", "country": "IND", "box": [70.5, 21.5, 72.0, 22.8], "point": [71.25, 22.15], "group": "Asia", "grows": "Cotton and groundnuts"},
    {"id": "cauvery", "name": "Cauvery delta (Tamil Nadu)", "country": "IND", "box": [78.9, 10.5, 79.8, 11.2], "point": [79.35, 10.85], "group": "Asia", "grows": "Rice (watered)"},
    {"id": "sindh", "name": "Lower Indus (Sindh, Pakistan)", "country": "PAK", "box": [68.0, 25.5, 69.0, 27.0], "point": [68.5, 26.25], "group": "Asia", "grows": "Rice, cotton, wheat and sugarcane (watered)"},
    {"id": "sanjiang", "name": "Sanjiang plain (Heilongjiang)", "country": "CHN", "box": [131.5, 46.5, 133.5, 47.5], "point": [132.5, 47.0], "group": "Asia", "grows": "Rice and soybeans"},
    {"id": "inner_mongolia", "name": "Horqin (eastern Inner Mongolia)", "country": "CHN", "box": [122.0, 43.3, 124.0, 44.5], "point": [123.0, 43.9], "group": "Asia", "grows": "Maize and cattle"},
    {"id": "hunan", "name": "Dongting lake plain (Hunan)", "country": "CHN", "box": [111.8, 28.0, 113.0, 29.2], "point": [112.4, 28.6], "group": "Asia", "grows": "Rice and rapeseed"},
    {"id": "guangxi", "name": "Guangxi cane belt (China)", "country": "CHN", "box": [107.8, 22.3, 109.0, 23.2], "point": [108.4, 22.75], "group": "Asia", "grows": "Sugarcane"},
    {"id": "isan", "name": "Northeast Thailand (Isan)", "country": "THA", "box": [102.0, 15.5, 104.0, 16.8], "point": [103.0, 16.15], "group": "Asia", "grows": "Rice, cassava and sugarcane"},
    {"id": "red_river_vn", "name": "Red River delta (Vietnam)", "country": "VNM", "box": [105.8, 20.2, 106.6, 20.9], "point": [106.2, 20.55], "group": "Asia", "grows": "Rice (watered)"},
    {"id": "cambodia", "name": "Tonlé Sap plain (Cambodia)", "country": "KHM", "box": [104.0, 11.5, 105.2, 12.5], "point": [104.6, 12.0], "group": "Asia", "grows": "Rice"},
    {"id": "johor", "name": "Johor (Malaysia)", "country": "MYS", "box": [102.8, 1.8, 103.8, 2.5], "point": [103.3, 2.15], "group": "Asia", "grows": "Oil palm"},
    {"id": "riau", "name": "Riau (Sumatra, Indonesia)", "country": "IDN", "box": [101.0, 0.2, 102.0, 1.2], "point": [101.5, 0.7], "group": "Asia", "grows": "Oil palm"},
    {"id": "tokachi", "name": "Tokachi (Hokkaido, Japan)", "country": "JPN", "box": [142.8, 42.6, 143.6, 43.2], "point": [143.2, 42.9], "group": "Asia", "grows": "Wheat, potatoes, sugar beet and dairy"},
    {"id": "khuzestan", "name": "Khuzestan (Iran)", "country": "IRN", "box": [48.5, 31.5, 49.5, 32.3], "point": [49.0, 31.9], "group": "Asia", "grows": "Wheat, maize and sugarcane (watered)"},
    {"id": "tanzania_highlands", "name": "Southern Highlands (Tanzania)", "country": "TZA", "box": [33.0, -9.2, 34.5, -8.2], "point": [33.75, -8.7], "group": "Africa", "grows": "Maize, beans and tea"},
    {"id": "malawi_central", "name": "Central Malawi (Lilongwe plain)", "country": "MWI", "box": [33.3, -14.2, 34.0, -13.2], "point": [33.65, -13.7], "group": "Africa", "grows": "Maize, tobacco and groundnuts"},
    {"id": "mashonaland", "name": "Mashonaland (Zimbabwe)", "country": "ZWE", "box": [30.5, -17.8, 31.8, -16.8], "point": [31.15, -17.3], "group": "Africa", "grows": "Maize, tobacco and soybeans"},
    {"id": "ivory_coast_cocoa", "name": "Cocoa belt (Côte d'Ivoire)", "country": "CIV", "box": [-6.8, 5.5, -5.5, 6.8], "point": [-6.15, 6.15], "group": "Africa", "grows": "Cocoa"},
    {"id": "ghana_cocoa", "name": "Ashanti cocoa belt (Ghana)", "country": "GHA", "box": [-2.5, 6.3, -1.2, 7.2], "point": [-1.85, 6.75], "group": "Africa", "grows": "Cocoa"},
    {"id": "uganda_east", "name": "Eastern Uganda", "country": "UGA", "box": [32.5, 0.3, 33.5, 1.2], "point": [33.0, 0.75], "group": "Africa", "grows": "Maize, coffee and sugarcane"},
    {"id": "western_cape", "name": "Swartland (Western Cape)", "country": "ZAF", "box": [18.6, -34.0, 20.0, -33.0], "point": [19.3, -33.5], "group": "Africa", "grows": "Wheat, canola and vineyards"},
    {"id": "tunisia_north", "name": "Northern Tunisia", "country": "TUN", "box": [9.0, 36.2, 10.2, 36.9], "point": [9.6, 36.55], "group": "Africa", "grows": "Wheat, barley and olives"},
    {"id": "ethiopia_gojjam", "name": "Gojjam (Amhara, Ethiopia)", "country": "ETH", "box": [36.8, 10.2, 37.8, 11.0], "point": [37.3, 10.6], "group": "Africa", "grows": "Maize, teff and wheat"},
]
GROUPS = ("New Zealand", "Australia", "North America", "Latin America", "Europe and the Black Sea", "Asia", "Africa")
# Regions mostly under tree crops (cocoa, coffee, oil palm, olives, kiwifruit): the trees stay green through the
# harvest, so greenness against usual says little about the crop there; the tab says so.
TREE_CROPS = {"minas_coffee", "colombia_coffee", "ivory_coast_cocoa", "ghana_cocoa", "johor", "riau", "andalusia", "bay_of_plenty"}
# Regions where most fields are watered: browning there says less about rain.
IRRIGATED = {"canterbury", "central_valley", "punjab", "punjab_pk", "nile_delta", "mekong_delta", "murray_darling", "nebraska_platte", "sinaloa",
             "fergana", "godavari_delta", "java", "xinjiang_cotton", "sudan_gezira", "texas_high_plains", "po_valley",
             "marlborough", "burdekin", "idaho_snake", "chile_central", "cauvery", "sindh", "red_river_vn", "khuzestan"}


def active(settings: dict | None = None) -> list[dict]:
    """The regions read now: all of them, or only the core fourteen when watch_regions_world is off."""
    if settings is not None and settings.get("watch_regions_world", True) is False:
        return [r for r in REGIONS if r.get("core")]
    return REGIONS


REGION_IDS = {r["id"] for r in REGIONS}

# NZ districts with most new building in one area: district (as Stats NZ names it), area, box
GROWTH: list[dict] = [
    {"district": "Selwyn District", "area": "Rolleston and Lincoln", "box": [172.33, -43.68, 172.53, -43.56]},
    {"district": "Waimakariri District", "area": "Rangiora, Kaiapoi and Pegasus", "box": [172.55, -43.40, 172.73, -43.28]},
    {"district": "Christchurch City", "area": "Christchurch", "box": [172.52, -43.58, 172.72, -43.47]},
    {"district": "Hamilton City", "area": "Hamilton", "box": [175.20, -37.85, 175.36, -37.73]},
    {"district": "Tauranga City", "area": "Tauranga and Pāpāmoa", "box": [176.10, -37.75, 176.30, -37.64]},
    {"district": "Palmerston North City", "area": "Palmerston North", "box": [175.55, -40.40, 175.70, -40.31]},
    {"district": "Nelson City", "area": "Nelson", "box": [173.20, -41.33, 173.36, -41.24]},
    {"district": "Kapiti Coast District", "area": "Paraparaumu to Waikanae", "box": [174.96, -40.94, 175.10, -40.85]},
    {"district": "Whangarei District", "area": "Whangārei", "box": [174.26, -35.78, 174.40, -35.69]},
    {"district": "Invercargill City", "area": "Invercargill", "box": [168.30, -46.45, 168.43, -46.37]},
]
HOME_M2 = (300, 2500)     # built-up land per new home, in m², that counts as agreeing


def _dir() -> Path:
    d = local.home() / "live" / "regions"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(p: Path, data) -> None:
    tmp = local.spare(p)
    tmp.write_text(json.dumps(data), encoding="utf-8")
    local.swap(tmp, p)


def region(rid: str) -> dict:
    r = next((r for r in REGIONS if r["id"] == rid), None)
    if not r:
        raise KeyError(rid)
    return r


# ----------------------------------------------------------------------------- sample fields
def _samples_file() -> Path:
    return _dir() / "samples.json"


def samples() -> dict:
    """{region id: {"fields": [...], "dropped": [[lon, lat], ...], "tried": n, "note": str|None}}"""
    return _read(_samples_file(), {})


def _save_samples(d: dict) -> None:
    _write(_samples_file(), d)


# What was worked out from files, kept until one of them changes. The Regions tab asks for all 132 regions at once: each
# used to read the whole samples file and its twenty fields' readings again, 8 to 14 s a visit on the full data.
_KEPT: dict[tuple, tuple[tuple, object]] = {}


def _stamp(p: Path) -> tuple[int, int] | None:
    try:
        st = p.stat()
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None


def _until_changed(name: tuple, stamp: tuple, make: Callable[[], object]):
    """`make()`'s answer, kept while `stamp` (the files it reads and the day) stays the same. Read it, never change it."""
    hit = _KEPT.get(name)
    if hit and hit[0] == stamp:
        return hit[1]
    v = make()
    _KEPT[name] = (stamp, v)
    return v


def _samples_seen() -> dict:
    """samples() for reading only: the one copy in memory."""
    f = _samples_file()
    return _until_changed(("samples",), (str(f), _stamp(f)), samples)  # type: ignore[return-value]


def _sample_id(rid: str, lon: float, lat: float) -> str:
    return hashlib.sha1(f"region|{rid}|{lon:.5f}|{lat:.5f}".encode()).hexdigest()[:10]


def candidates(box: list[float], n: int = 81) -> list[tuple[float, float]]:
    """Points spread over a box (a 9 x 9 grid with a fixed jitter), centre first."""
    w, s, e, nn = box
    k = int(round(n ** 0.5))
    pts = []
    for i in range(k):
        for j in range(k):
            jx = ((i * 7 + j * 3) % 5 - 2) * 0.04
            jy = ((i * 3 + j * 7) % 5 - 2) * 0.04
            pts.append((w + (e - w) * (i + 0.5 + jx) / k, s + (nn - s) * (j + 0.5 + jy) / k))
    cx, cy = (w + e) / 2, (s + nn) / 2
    return sorted(pts, key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)


def want_samples(settings: dict | None = None) -> int:
    lo, hi = SAMPLES_RANGE
    try:
        n = int((settings or {}).get("region_samples", SAMPLES))
    except (TypeError, ValueError):
        n = SAMPLES
    return max(lo, min(hi, n))


def _box_sum(a, size):
    import numpy as np

    c = np.pad(a.astype(np.int32).cumsum(-2).cumsum(-1), [(0, 0)] * (a.ndim - 2) + [(1, 0), (1, 0)])
    return c[..., size:, size:] - c[..., :-size, size:] - c[..., size:, :-size] + c[..., :-size, :-size]


def farm_spots(stack, block: int = 12, margin: int = 8, most: int = PER_TILE):
    """In one tile's yearly kinds (years x H x W), up to `most` blocks, nearest the middle first and kept
    apart, that were at least FARM_SHARE crops or grassland in every year, never built-up inside, with at
    most NEAR_BAD built-up or water within `margin` pixels in any year. A few odd pixels (a shed, a wet
    corner, one year mapped as bare) no longer rule a place out. Returns [(row, col, kind)], kind 'crops'
    or 'grass'."""
    import numpy as np

    crops, grass = KINDS.index("crops"), KINDS.index("grass")
    built, water = KINDS.index("built"), KINDS.index("water")
    h, w = stack.shape[1:]
    big = block + 2 * margin
    if h < big or w < big:
        return []
    farm = (stack == crops) | (stack == grass)
    share = _box_sum(farm, block).min(axis=0)  # the worst year
    built_in = _box_sum((stack == built).any(axis=0), block)
    bad = _box_sum(((stack == built) | (stack == water)), big).max(axis=0)
    ok_farm = (share >= FARM_SHARE * block * block) & (built_in == 0)
    ok_farm = ok_farm[margin:h - block - margin + 1, margin:w - block - margin + 1]
    no_bad = bad <= NEAR_BAD * big * big
    good = ok_farm[: no_bad.shape[0], : no_bad.shape[1]] & no_bad[: ok_farm.shape[0], : ok_farm.shape[1]]
    ys, xs = np.nonzero(good)
    if not len(ys):
        return []
    cy, cx = (h - big) / 2, (w - big) / 2
    order = np.argsort((ys - cy) ** 2 + (xs - cx) ** 2)
    out: list[tuple[int, int, str]] = []
    for i in order:
        r, c = int(ys[i]) + margin + block // 2, int(xs[i]) + margin + block // 2
        if any(abs(r - a) < big and abs(c - b) < big for a, b, _ in out):
            continue
        yrs = stack[:, r - block // 2: r + block // 2, c - block // 2: c + block // 2]
        out.append((r, c, "crops" if (yrs[-1] == crops).mean() >= 0.5 else "grass"))
        if len(out) >= most:
            break
    return out


def farm_spot(stack, block: int = 12, margin: int = 8):
    """The one block nearest the middle (see farm_spots), or None."""
    got = farm_spots(stack, block, margin, most=1)
    return got[0] if got else None


def still_farm(stack, row: int, col: int, block: int = 12) -> tuple[bool, str | None]:
    """Is the block round (row, col) still mostly crops or grassland in the newest yearly map? If not, what it is now."""
    import numpy as np

    last = stack[-1, max(0, row - block // 2): row + block // 2, max(0, col - block // 2): col + block // 2]
    if last.size == 0:
        return True, None
    farm = np.isin(last, [KINDS.index("crops"), KINDS.index("grass")]).mean()
    if farm >= STILL_FARM:
        return True, None
    vals, counts = np.unique(last[last >= 0], return_counts=True)
    now = KINDS[int(vals[counts.argmax()])] if len(vals) else None
    return False, now


def pick_samples(rid: str, stack_for=None, want: int = SAMPLES, max_tries: int = 40) -> dict:
    """Fills a region up to `want` sample fields, trying grid points not tried before."""
    from worldmodel_api import landwatch, spotting, tiles

    r = region(rid)
    stack_for = stack_for or (lambda z, x, y: landwatch.year_stack(z, x, y))
    all_ = samples()
    d = all_.setdefault(rid, {"fields": [], "dropped": [], "tried": 0, "note": None})
    have = d["fields"]
    tried = 0
    pts = candidates(r["box"])
    if len(have) < want and d.get("rules", 1) < PICK_RULES:  # looser rules: every place is worth a second look
        d["tried"], d["rules"], d["note"] = 0, PICK_RULES, None
    for lon, lat in pts[d.get("tried", 0):]:
        if len(have) >= want or tried >= max_tries:
            break
        tried += 1
        d["tried"] = d.get("tried", 0) + 1
        x, y = tiles.tile_of(lon, lat, landwatch.ZOOM)
        st = stack_for(landwatch.ZOOM, x, y)
        if st is None:
            continue
        lon_g, lat_g = spotting._pixel_lonlat(landwatch.ZOOM, x, y, st.shape[1])
        for row, col, kind in farm_spots(st):
            if len(have) >= want:
                break
            plon, plat = round(float(lon_g[row, col]), 5), round(float(lat_g[row, col]), 5)
            if any(abs(plon - a) < 0.01 and abs(plat - b) < 0.01 for a, b in d.get("dropped", [])):
                continue
            if any(abs(plon - f["lon"]) < 0.005 and abs(plat - f["lat"]) < 0.005 for f in have):
                continue
            have.append({"id": _sample_id(rid, plon, plat), "name": f"{r['name']} sample {_next_number(have)}", "lon": plon, "lat": plat,
                         "kind": kind, "geometry": {"type": "Polygon", "coordinates": fieldwatch.box_around(plon, plat, SAMPLE_METRES / 2)},
                         "picked": date.today().isoformat(), "land_checked": date.today().isoformat()})
    if len(have) < want and d.get("tried", 0) >= len(pts):
        d["note"] = (f"Only {len(have)} of {want} places found in this region that were mostly crops or grassland in every yearly map "
                     "with little built-up or water round them.")
    elif len(have) >= want:
        d["note"] = None
    all_[rid] = d
    _save_samples(all_)
    return d


def _next_number(have: list[dict]) -> int:
    used = {int(m.group(1)) for f in have if (m := re.search(r"sample (\d+)$", f.get("name", "")))}
    return next(i for i in range(1, len(have) + 2) if i not in used)


def land_check(rid: str, stack_for=None, today: date | None = None, every_days: int = LAND_CHECK_DAYS) -> list[dict]:
    """Looks again at each sample field's land in the newest yearly map (once a month). A field that is
    no longer mostly crops or grassland (built on, planted in trees, flooded) is swapped out, and the swap
    is noted so the region page can say why. Returns the swaps made."""
    from worldmodel_api import landwatch, spotting, tiles

    today = today or date.today()
    stack_for = stack_for or (lambda z, x, y: landwatch.year_stack(z, x, y))
    all_ = samples()
    d = all_.get(rid) or {}
    swaps = []
    for f in list(d.get("fields", [])):
        last = f.get("land_checked") or f.get("picked")
        if last and (today - date.fromisoformat(last)).days < every_days:
            continue
        x, y = tiles.tile_of(f["lon"], f["lat"], landwatch.ZOOM)
        st = stack_for(landwatch.ZOOM, x, y)
        if st is None:
            continue
        lon_g, lat_g = spotting._pixel_lonlat(landwatch.ZOOM, x, y, st.shape[1])
        import numpy as np

        row = int(np.abs(lat_g[:, 0] - f["lat"]).argmin())
        col = int(np.abs(lon_g[0, :] - f["lon"]).argmin())
        ok, now = still_farm(st, row, col)
        f["land_checked"] = today.isoformat()
        if not ok:
            d["fields"] = [g for g in d["fields"] if g["id"] != f["id"]]
            d.setdefault("dropped", []).append([f["lon"], f["lat"]])
            swap = {"name": f["name"], "lon": f["lon"], "lat": f["lat"], "was": f.get("kind"), "now": now, "day": today.isoformat()}
            d.setdefault("swaps", []).append(swap)
            d["swaps"] = d["swaps"][-20:]
            swaps.append(swap)
            try:
                fieldwatch._readings_file(f["id"]).unlink(missing_ok=True)
            except OSError:
                pass
    if d:
        all_[rid] = d
        _save_samples(all_)
    return swaps


def drop_sample(rid: str, fid: str) -> dict:
    """Takes one sample field out (it will not be picked again); a new one is picked next time."""
    all_ = samples()
    d = all_.get(rid) or {}
    f = next((f for f in d.get("fields", []) if f["id"] == fid), None)
    if not f:
        raise KeyError(fid)
    d["fields"] = [g for g in d["fields"] if g["id"] != fid]
    d.setdefault("dropped", []).append([f["lon"], f["lat"]])
    all_[rid] = d
    _save_samples(all_)
    try:
        fieldwatch._readings_file(fid).unlink(missing_ok=True)
    except OSError:
        pass
    return d


# ----------------------------------------------------------------------------- the regional line
@lru_cache(maxsize=16384)
def _doy(day: str) -> int:  # kept: the watches' look asked it over a million times for a few thousand days
    return date.fromisoformat(day).timetuple().tm_yday


def _near_doy(a: int, b: int, window: int) -> bool:
    d = abs(a - b)
    return min(d, 365 - d) <= window


def _pct(vals: list[float], q: float) -> float:
    v = sorted(vals)
    if not v:
        return float("nan")
    k = (len(v) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def signal(rid: str, today: date | None = None, readings_of=None) -> dict:
    """This season's greenness across a region's sample fields against the past years, and a verdict.
    Kept until the region's sample fields or their readings change."""
    today = today or date.today()
    if readings_of is not None:
        return _signal(rid, today, readings_of)
    ids = [f["id"] for f in (_samples_seen().get(rid) or {}).get("fields", [])]
    folder = fieldwatch.readings_dir()
    stamp = (today, str(folder), tuple((i, _stamp(folder / f"{i}.json")) for i in ids), _stamp(_samples_file()))
    return dict(_until_changed(("signal", rid), stamp, lambda: _signal(rid, today, fieldwatch.readings)))  # type: ignore[call-overload]


def _signal(rid: str, today: date, readings_of) -> dict:
    r = region(rid)
    d = _samples_seen().get(rid) or {}
    cut = today - timedelta(days=365)
    recent_cut = (today - timedelta(days=RECENT_DAYS)).isoformat()
    per_field, past_all, now_all = [], [], []
    for f in d.get("fields", []):
        rows = list((readings_of(f["id"]) or {}).get("rows", {}).values())
        fl = fieldwatch.flags(rows, today)
        now_all += [(p["day"], p["ndvi"], p["usual"]) for p in fl["line"]]
        past_all += [(p["day"], p["ndvi"]) for p in fl["past"]]
        rec = [p for p in fl["line"] if p["day"] >= recent_cut and p["usual"] is not None]
        if rec:
            per_field.append({"id": f["id"], "diff": sum(p["ndvi"] - p["usual"] for p in rec) / len(rec),
                              "usual": sum(p["usual"] for p in rec) / len(rec), "pictures": len(rec)})
    # the line: ten-day steps over the last year. Past readings are sorted by day of the year once, and this
    # season's by day, so each step picks its readings straight away (scanning every reading for every step took
    # most of the watches' look on the full sample: tens of millions of checks per pass).
    by_doy: dict[int, list[float]] = {}
    for dd, v in past_all:
        by_doy.setdefault(_doy(dd), []).append(v)
    now_sorted = sorted(((dd, v) for dd, v, _ in now_all), key=lambda t: t[0])
    now_days = [dd for dd, _ in now_sorted]

    def near(mid: date) -> list[float]:
        return [v for a in fieldwatch._near_days(mid.timetuple().tm_yday, 12) for v in by_doy.get(a, ())]

    line = []
    start = cut.toordinal() // THIS_BIN
    for k in range(start, today.toordinal() // THIS_BIN + 1):
        a, b = date.fromordinal(k * THIS_BIN), date.fromordinal(k * THIS_BIN + THIS_BIN - 1)
        vals = [v for _, v in now_sorted[bisect_left(now_days, a.isoformat()):bisect_right(now_days, b.isoformat())]]
        mid = a + timedelta(days=THIS_BIN // 2)
        past = near(mid)
        line.append({"day": mid.isoformat(), "ndvi": round(median(vals), 3) if vals else None, "n": len(vals),
                     "low": round(_pct(past, 0.25), 3) if len(past) >= 4 else None,
                     "high": round(_pct(past, 0.75), 3) if len(past) >= 4 else None})
    # the usual range for the next weeks, from the same past years
    ahead = []
    for k in range(1, AHEAD_STEPS + 1):
        mid = today + timedelta(days=k * THIS_BIN)
        past = near(mid)
        if len(past) >= 4:
            ahead.append({"day": mid.isoformat(), "low": round(_pct(past, 0.25), 3), "high": round(_pct(past, 0.75), 3)})
    out = {"id": rid, "name": r["name"], "country": r["country"], "box": r["box"], "fields": len(d.get("fields", [])),
           "fields_read": len(per_field), "line": line, "note": d.get("note"), "verdict": None, "label": None, "confidence": None,
           "diff": None, "below": 0, "above": 0, "pictures": sum(p["pictures"] for p in per_field)}
    out["ahead"] = greenness_ahead(ahead, None, today)
    if len(per_field) < 4:
        out["label"] = "Not enough clear pictures yet" if d.get("fields") else "Sample fields not picked yet"
        return out
    diff = median(p["diff"] for p in per_field)
    usual = median(p["usual"] for p in per_field)
    below = sum(1 for p in per_field if p["diff"] <= -OFF_DIFF)
    above = sum(1 for p in per_field if p["diff"] >= OFF_DIFF)
    n = len(per_field)
    out.update(diff=round(diff, 3), below=below, above=above, usual=round(usual, 3))
    out["ahead"] = greenness_ahead(ahead, diff, today)
    if usual < OFF_SEASON:
        out.update(verdict="off_season", label="Off season: fields bare as usual, not judged")
        return out
    need = max(4, (n + 1) // 2)

    def conf(k: int) -> str:
        return "high" if k >= max(8, n * 2 // 3) and out["pictures"] >= 12 else "medium" if k >= max(6, n // 2) else "low"

    if below >= need:
        out.update(verdict="browner", confidence=conf(below), label=f"Browner than usual: {below} of {n} sample fields below their usual greenness")
    elif above >= need:
        out.update(verdict="greener", confidence=conf(above), label=f"Greener than usual: {above} of {n} sample fields above their usual greenness")
    else:
        out.update(verdict="usual", label="Usual for the date" if abs(diff) < 0.08 else
                   ("A little below usual" if diff < 0 else "A little greener than usual"))
    return out


MONTH_ABBR = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def season(r: dict, line: list[dict] | None = None, today: date | None = None) -> dict:
    """Which half of the world a region is in, its season now, and when its fields are usually greenest
    (from the usual range over the last year), so northern and southern regions read the right way round."""
    today = today or date.today()
    lat = r["point"][1]
    hemi = "tropics" if abs(lat) < 23.5 else "north" if lat > 0 else "south"
    m = today.month
    north = {12: "Winter", 1: "Winter", 2: "Winter", 3: "Spring", 4: "Spring", 5: "Spring", 6: "Summer", 7: "Summer", 8: "Summer",
             9: "Autumn", 10: "Autumn", 11: "Autumn"}[m]
    flip = {"Winter": "Summer", "Summer": "Winter", "Spring": "Autumn", "Autumn": "Spring"}
    now = north if lat >= 0 else flip[north]
    if hemi == "tropics":
        now = f"{now} (tropics: wet and dry seasons matter more)"
    greenest = None
    mids = [((p["low"] + p["high"]) / 2, p["day"]) for p in (line or []) if p.get("low") is not None and p.get("high") is not None]
    if len(mids) >= 12:
        top = max(v for v, _ in mids)
        months = {int(d[5:7]) for v, d in mids if v >= top * 0.9}
        run = next((st for st in range(1, 13) if {(st - 1 + i) % 12 + 1 for i in range(len(months))} == months), None)
        if run is not None:  # one run of months, also across the new year (Dec-Feb)
            last = (run - 1 + len(months) - 1) % 12 + 1
            greenest = MONTH_ABBR[run - 1] if len(months) == 1 else f"{MONTH_ABBR[run - 1]}-{MONTH_ABBR[last - 1]}"
        else:
            greenest = ", ".join(MONTH_ABBR[k - 1] for k in sorted(months))
    return {"hemisphere": hemi, "now": now, "greenest": greenest}


def years_layered(rid: str, readings_of=None, years: int = 4) -> list[dict]:
    """Each season's greenness in ten-day steps (the typical sample field per step), for this season and the past
    ones the sample fields have pictures for: to lay this season over last season. North of the equator a season
    is a calendar year (January to December); south of it July to June, so a summer crop is not cut in two at the
    new year. Each point has x: its date in a fixed year (2001, or 2001-07 to 2002-06 in the south) for the chart."""
    readings_of = readings_of or (lambda fid: fieldwatch.readings(fid))
    south = region(rid)["point"][1] < 0
    first = date(2001, 7, 1) if south else date(2001, 1, 1)
    d = _samples_seen().get(rid) or {}
    per: dict[int, dict[int, list[float]]] = {}
    for f in d.get("fields", []):
        fl = fieldwatch.flags(list((readings_of(f["id"]) or {}).get("rows", {}).values()))
        for day, v in [(p["day"], p["ndvi"]) for p in fl["line"] + fl["past"]]:
            if v is None:
                continue
            dd = date.fromisoformat(day)
            season = dd.year - 1 if south and dd.month < 7 else dd.year
            start = date(season, 7, 1) if south else date(season, 1, 1)
            k = min(36, (dd - start).days // THIS_BIN)
            per.setdefault(season, {}).setdefault(k, []).append(v)
    out = []
    for yr in sorted(per)[-years:][::-1]:
        pts = []
        for k, v in sorted(per[yr].items()):
            x = first + timedelta(days=k * THIS_BIN + THIS_BIN // 2)
            pts.append({"step": k, "day": x.strftime("%m-%d"), "x": x.isoformat(), "ndvi": round(median(v), 3), "n": len(v)})
        if len(pts) >= 3:
            out.append({"year": yr, "label": f"{yr}-{str(yr + 1)[2:]}" if south else str(yr), "points": pts})
    return out


def guess_check(rid: str, readings_of=None) -> dict | None:
    """How the rough guess ahead would have done here: from each past ten-day step with a reading, the guess for each
    of the next AHEAD_STEPS steps (usual middle plus the gap halving each GAP_HALF_DAYS) against what was then read,
    set beside the plain usual middle. Usual ranges come from the other years only, so a year is not judged
    against itself. Returns the cases, how often the guess was closer, and the typical miss of each."""
    readings_of = readings_of or (lambda fid: fieldwatch.readings(fid))
    d = _samples_seen().get(rid) or {}
    pts: list[tuple[str, float]] = []
    for f in d.get("fields", []):
        fl = fieldwatch.flags(list((readings_of(f["id"]) or {}).get("rows", {}).values()))
        pts += [(p["day"], p["ndvi"]) for p in fl["line"] + fl["past"] if p["ndvi"] is not None]
    if len(pts) < 40:
        return None
    bins: dict[int, list[float]] = {}
    for day, v in pts:
        bins.setdefault(date.fromisoformat(day).toordinal() // THIS_BIN, []).append(v)
    med = {k: median(v) for k, v in bins.items() if len(v) >= 3}

    def usual(k: int) -> float | None:
        mid = date.fromordinal(k * THIS_BIN + THIS_BIN // 2)
        other = [v for day, v in pts if date.fromisoformat(day).year != mid.year and _near_doy(_doy(day), mid.timetuple().tm_yday, 12)]
        return (_pct(other, 0.25) + _pct(other, 0.75)) / 2 if len(other) >= 4 else None

    cache: dict[int, float | None] = {}

    def u(k: int) -> float | None:
        if k not in cache:
            cache[k] = usual(k)
        return cache[k]

    better = cases = 0
    miss_g, miss_u = [], []
    for k, m in med.items():
        u0 = u(k)
        if u0 is None or u0 < OFF_SEASON:
            continue
        gap = m - u0
        for j in range(1, AHEAD_STEPS + 1):
            if k + j not in med or (uj := u(k + j)) is None:
                continue
            g = uj + gap * 0.5 ** (j * THIS_BIN / GAP_HALF_DAYS)
            eg, eu = abs(g - med[k + j]), abs(uj - med[k + j])
            cases += 1
            better += eg < eu
            miss_g.append(eg)
            miss_u.append(eu)
    if cases < 20:
        return {"cases": cases, "better_pct": None, "miss_guess": None, "miss_usual": None, "show": False}
    mg, mu = median(miss_g), median(miss_u)
    return {"cases": cases, "better_pct": round(better / cases * 100), "miss_guess": round(mg, 3), "miss_usual": round(mu, 3),
            "show": mg < mu}


def greenness_ahead(ahead: list[dict], gap: float | None, today: date) -> list[dict]:
    """Where a region's greenness is likely heading: the usual range for each coming ten-day step, and a rough
    guess that starts from the middle of that range plus today's gap to usual, the gap halving every month
    (dry or wet spells usually ease). It is a guide to the direction, not a forecast model."""
    out = []
    for a in ahead:
        mid = (a["low"] + a["high"]) / 2
        days = (date.fromisoformat(a["day"]) - today).days
        guess = mid + (gap or 0) * 0.5 ** (days / GAP_HALF_DAYS) if gap is not None else None
        out.append({**a, "guess": round(max(0.0, min(1.0, guess)), 3) if guess is not None else None})
    return out


# ----------------------------------------------------------------------------- rain and soil moisture
def _get(url: str, params: dict | None = None, timeout: float = 90):
    import httpx

    with httpx.Client(timeout=timeout, headers=UA, follow_redirects=True) as c:
        return c.get(url, params=params)


class Deferred(Exception):
    """Left for a later round: today's Open-Meteo allowance is spent (or the site said too many requests)."""


_OM = {"budget": OM_BUDGET}
_OM_LOCK = threading.Lock()


def om_weight(days: int, variables: int = 1) -> float:
    """What Open-Meteo counts a request as: one call per two weeks of days, per ten variables (at least one)."""
    return max(1.0, days / 14) * max(1, -(-variables // 10))


def om_use(today: date | None = None) -> dict:
    """Today's (UTC) Open-Meteo use by the farming regions: {"day", "used", "stopped"}."""
    day = (today or datetime.now(UTC).date()).isoformat()
    got = _read(_dir() / OM_FILE, {})
    return got if got.get("day") == day else {"day": day, "used": 0.0, "stopped": False}


def om_spend(weight: float, *, status: int | None = None, check: bool = True) -> None:
    """Counts a request against today's allowance; raises Deferred when it would go over, or after a 429."""
    with _OM_LOCK:
        u = om_use()
        if check and (u.get("stopped") or u["used"] + weight > _OM["budget"]):
            raise Deferred(f"Open-Meteo allowance for today used ({round(u['used'])} of {_OM['budget']})")
        if status is None:
            u["used"] = round(u["used"] + weight, 1)
        elif status == 429:
            u["stopped"] = True
        _write(_dir() / OM_FILE, u)
    if status == 429:
        raise Deferred("Open-Meteo said too many requests today")


def _utc_day() -> date:
    """Open-Meteo's archive refuses (HTTP 400) an end date after today's date in UTC, and until 1 pm New Zealand's
    date is a day ahead of it: every round in the quiet hours was refused that way until December 2026."""
    return datetime.now(UTC).date()


def _daily(lon: float, lat: float, start: date, end: date, fields: str, get: Get) -> dict:
    cost = om_weight((end - start).days + 1, len(fields.split(",")))
    om_spend(cost)
    r = get(ARCHIVE, {"latitude": lat, "longitude": lon, "start_date": start.isoformat(), "end_date": end.isoformat(),
                      "daily": fields, "timezone": "GMT"})
    if getattr(r, "status_code", 0) == 429:
        om_spend(0, status=429, check=False)
    if getattr(r, "status_code", 0) != 200:
        om_spend(-cost, check=False)  # refused: no figures came, so it does not use up the day
        raise RuntimeError(f"Open-Meteo answered {getattr(r, 'status_code', '?')}: {str(getattr(r, 'text', ''))[:200]}")
    return r.json().get("daily") or {}


def _weather_file(rid: str) -> Path:
    return _dir() / f"weather-{rid}.json"


def weather_refresh(rid: str, get: Get | None = None, today: date | None = None, force: bool = False) -> dict:
    """Keeps a region's daily rain and topsoil moisture since 2015 (only the newest days are asked again). The
    1991-2020 normals come after, from normals_refresh."""
    get = get or _get
    today = today or _utc_day()
    r = region(rid)
    f = _weather_file(rid)
    data = _read(f, {})
    lon, lat = r["point"]
    if "recent" not in data:
        first = date(SOIL_FROM, 1, 1)
        dd = _daily(lon, lat, first, today, "precipitation_sum,temperature_2m_mean,soil_moisture_0_to_7cm_mean", get)
        rain, temp, soil = (list(dd.get("precipitation_sum") or []), list(dd.get("temperature_2m_mean") or []),
                            list(dd.get("soil_moisture_0_to_7cm_mean") or []))
        if "normal_temp" not in data:  # this part of the normals' temperature is in hand already
            data["early_temp"] = {"start": first.isoformat(), "temp": temp[:(date(NORMAL_YEARS[1], 12, 31) - first).days + 1]}
        _climate_years(rid, dd.get("time") or [], temp, rain, today)
        while rain and rain[-1] is None and (not soil or soil[-1] is None):  # days not in yet
            rain.pop()
            soil.pop()
        data["recent"] = {"start": first.isoformat(), "rain": rain, "soil": soil}
        data["fetched"] = datetime.now(UTC).isoformat(timespec="seconds")
        _write(f, data)
        return data
    fetched = data.get("fetched")
    if force or not fetched or time.time() - datetime.fromisoformat(fetched).timestamp() >= WEATHER_EVERY:
        rec = data["recent"]
        have_to = date.fromisoformat(rec["start"]) + timedelta(days=len(rec["rain"]) - 1)
        ask_from = max(date.fromisoformat(rec["start"]), have_to - timedelta(days=30))  # the last weeks are revised
        dd = _daily(lon, lat, ask_from, today, "precipitation_sum,soil_moisture_0_to_7cm_mean", get)
        keep = (ask_from - date.fromisoformat(rec["start"])).days
        rain, soil = rec["rain"][:keep], rec["soil"][:keep]
        rain += dd.get("precipitation_sum") or []
        soil += dd.get("soil_moisture_0_to_7cm_mean") or []
        while rain and rain[-1] is None and (not soil or soil[-1] is None):  # days not in yet
            rain.pop()
            soil.pop()
        data["recent"] = {"start": rec["start"], "rain": rain, "soil": soil}
        data["fetched"] = datetime.now(UTC).isoformat(timespec="seconds")
        _write(f, data)
    return data


def normals_refresh(rid: str, get: Get | None = None, today: date | None = None) -> dict:
    """The 1991-2020 daily rain and temperature behind the normals, asked for once: only the years before 2015 when
    the later ones are held already."""
    get = get or _get
    f = _weather_file(rid)
    data = _read(f, {})
    if "recent" not in data or ("normal" in data and "normal_temp" in data):
        return data
    lon, lat = region(rid)["point"]
    first, split, last = date(NORMAL_YEARS[0], 1, 1), date(SOIL_FROM, 1, 1), date(NORMAL_YEARS[1], 12, 31)
    n_late = (last - split).days + 1
    late_rain = data["recent"]["rain"][:n_late] if data["recent"]["start"] == split.isoformat() else []
    late_temp = (data.get("early_temp") or {}).get("temp") or []
    split_ok = len(late_rain) == n_late and ("normal_temp" in data or len(late_temp) == n_late)
    dd = _daily(lon, lat, first, split - timedelta(days=1) if split_ok else last, "precipitation_sum,temperature_2m_mean", get)
    rain, temp = list(dd.get("precipitation_sum") or []), list(dd.get("temperature_2m_mean") or [])
    _climate_years(rid, dd.get("time") or [], temp, rain, today)
    if "normal" not in data:
        data["normal"] = {"start": first.isoformat(), "rain": rain + (late_rain if split_ok else [])}
    if "normal_temp" not in data:
        data["normal_temp"] = {"start": first.isoformat(), "temp": temp + (late_temp if split_ok else [])}
    data.pop("early_temp", None)
    _write(f, data)
    return data


def _held(rid: str) -> tuple[bool, bool]:
    """(has the years since 2015, has the 1991-2020 normals)."""
    f = _weather_file(rid)

    def look() -> tuple[bool, bool]:
        d = _read(f, {})
        return "recent" in d, "normal" in d and "normal_temp" in d
    return _until_changed(("held", rid), (str(f), _stamp(f)), look)  # type: ignore[return-value]


def _rain_base(data: dict) -> tuple[dict[date, float], range, str]:
    """What rain is held against: 1991-2020, or the whole years since 2015 while those are still to come.
    (daily rain, its years, the words for them)."""
    if data.get("normal"):
        return _series(data["normal"], "rain"), range(NORMAL_YEARS[0], NORMAL_YEARS[1] + 1), f"{NORMAL_YEARS[0]}-{NORMAL_YEARS[1]}"
    rain = _series(data["recent"], "rain") if data.get("recent") else {}
    if not rain:
        return {}, range(0), ""
    a, b = SOIL_FROM, max(rain).year - 1
    return {d: v for d, v in rain.items() if d.year <= b}, range(a, b + 1), f"{a}-{b}"


def _series(block: dict, key: str) -> dict[date, float]:
    s = date.fromisoformat(block["start"])
    return {s + timedelta(days=i): v for i, v in enumerate(block.get(key) or []) if v is not None}


def weather_check(rid: str, data: dict | None = None) -> dict | None:
    """Rain in the last 60 days against 1991-2020, and topsoil moisture against the same weeks since 2015."""
    if data is None:
        f = _weather_file(rid)
        return _until_changed(("rain", rid), (str(f), _stamp(f)), lambda: weather_check(rid, _read(f, {})))  # type: ignore[return-value]
    if not data.get("recent"):
        return None
    rain_now = _series(data["recent"], "rain")
    soil = _series(data["recent"], "soil")
    if not rain_now:
        return None
    last = max(rain_now)
    win = [last - timedelta(days=i) for i in range(RAIN_DAYS)]
    got = [rain_now[d] for d in win if d in rain_now]
    if len(got) < RAIN_DAYS * 0.9:
        return None
    total = sum(got)
    normal, base_years, base = _rain_base(data)
    sums = []
    for yr in base_years:
        vals = []
        for d in win:
            try:
                dd = d.replace(year=yr - (last.year - d.year))
            except ValueError:  # 29 February
                dd = (d - timedelta(days=1)).replace(year=yr - (last.year - d.year))
            if dd in normal:
                vals.append(normal[dd])
        if len(vals) >= RAIN_DAYS * 0.9:
            sums.append(sum(vals) * RAIN_DAYS / len(vals))
    out = {"to": last.isoformat(), "rain_mm": round(total), "normal_mm": round(sum(sums) / len(sums)) if sums else None, "base": base}
    out["rain_pct"] = round(total / out["normal_mm"] * 100) if out["normal_mm"] else None
    # soil moisture: the last two weeks against the same two weeks each year since 2015
    swin = [last - timedelta(days=i) for i in range(SOIL_DAYS)]
    now_vals = [soil[d] for d in swin if d in soil]
    if len(now_vals) >= SOIL_DAYS // 2:
        now_mean = sum(now_vals) / len(now_vals)
        past = {}
        for yr in range(SOIL_FROM, last.year):
            vals = []
            for d in swin:
                try:
                    dd = d.replace(year=yr - (last.year - d.year))
                except ValueError:
                    continue
                if dd in soil:
                    vals.append(soil[dd])
            if len(vals) >= SOIL_DAYS // 2:
                past[yr] = sum(vals) / len(vals)
        out["soil"] = round(now_mean, 3)
        if past:
            lower = [y for y, v in past.items() if v <= now_mean]
            higher = [y for y, v in past.items() if v >= now_mean]
            if not lower:
                out["soil_words"] = f"topsoil the driest for the date since at least {SOIL_FROM}"
            elif not higher:
                out["soil_words"] = f"topsoil the wettest for the date since at least {SOIL_FROM}"
            else:
                out["soil_words"] = (f"topsoil drier than {len(higher)} of the {len(past)} years since {SOIL_FROM} at this date"
                                     if len(higher) > len(past) / 2 else
                                     f"topsoil wetter than {len(lower)} of the {len(past)} years since {SOIL_FROM} at this date")
    return out


def rain_months(rid: str, data: dict | None = None, months: int = 12) -> list[dict]:
    """Rain in each of the last `months` whole months against that month's 1991-2020 average, and the
    month's topsoil moisture against the same month since 2015 (lowest, middle, highest)."""
    data = data if data is not None else _read(_weather_file(rid), {})
    if not data.get("recent"):
        return []
    rain = _series(data["recent"], "rain")
    soil = _series(data["recent"], "soil")
    normal, _, _ = _rain_base(data)
    if not rain:
        return []
    last = max(rain)
    # the last whole month, unless the current one is nearly over
    end = date(last.year, last.month, 1) - timedelta(days=1) if last.day < 25 else last
    out = []
    y, m = end.year, end.month
    for _ in range(months):
        days = [d for d in rain if d.year == y and d.month == m]
        nm = {}
        for d, v in normal.items():
            if d.month == m:
                nm.setdefault(d.year, 0.0)
                nm[d.year] += v
        usual = sum(nm.values()) / len(nm) if nm else None
        sm = [soil[d] for d in days if d in soil]
        past = {}
        for d, v in soil.items():
            if d.month == m and d.year != y:
                past.setdefault(d.year, []).append(v)
        pm = sorted(sum(v) / len(v) for v in past.values() if v)
        out.append({"month": f"{y}-{m:02d}", "rain_mm": round(sum(rain[d] for d in days), 1) if len(days) >= 25 else None,
                    "usual_mm": round(usual, 1) if usual is not None else None,
                    "soil": round(sum(sm) / len(sm), 3) if sm else None,
                    "soil_low": round(pm[0], 3) if pm else None, "soil_mid": round(pm[len(pm) // 2], 3) if pm else None,
                    "soil_high": round(pm[-1], 3) if pm else None})
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    return out[::-1]


# ----------------------------------------------------------------------------- weather ahead
def outlook_refresh(rid: str, get: Get | None = None, force: bool = False) -> dict:
    """The next 16 days (Open-Meteo forecast) and the next months (ECMWF SEAS5 ensemble mean through Open-Meteo's
    seasonal API) at the region's weather point."""
    get = get or _get
    r = region(rid)
    lon, lat = r["point"]
    f = _weather_file(rid)
    data = _read(f, {})
    ah = data.get("ahead") or {}
    if not force and ah.get("fetched") and time.time() - datetime.fromisoformat(ah["fetched"]).timestamp() < OUTLOOK_EVERY:
        return data
    om_spend(om_weight(16, 2) + 1)  # the 16-day forecast and the seasonal months (raises Deferred when the day's allowance is used)
    out = {"fetched": datetime.now(UTC).isoformat(timespec="seconds")}

    def get(url, params, _get=get):  # one site down must not lose the other's answer
        try:
            rr = _get(url, params)
        except Exception as exc:  # noqa: BLE001
            log.warning("regionwatch: %s: %s", url, exc)
            return None
        if getattr(rr, "status_code", 0) == 429:
            try:
                om_spend(0, status=429, check=False)
            except Deferred:
                pass
        return rr
    rr = get(FORECAST, {"latitude": lat, "longitude": lon, "daily": "precipitation_sum,temperature_2m_mean", "forecast_days": 16, "timezone": "GMT"})
    if getattr(rr, "status_code", 0) == 200:
        d = rr.json().get("daily") or {}
        out["days"] = {"time": d.get("time") or [], "rain": d.get("precipitation_sum") or [], "temp": d.get("temperature_2m_mean") or []}
    else:
        out["days_error"] = (f"Open-Meteo forecast answered {rr.status_code}" if rr is not None else "Open-Meteo forecast could not be reached")
    asks = ["temperature_2m_mean,precipitation_mean,temperature_2m_anomaly,precipitation_anomaly", "temperature_2m_mean,precipitation_mean"]
    for monthly in asks:  # the anomaly names are tried first; without them the months are set against ERA5's normals
        rr = get(SEASONAL, {"latitude": lat, "longitude": lon, "monthly": monthly, "models": "ecmwf_seas5_ensemble_mean"})
        if getattr(rr, "status_code", 0) == 200:
            out["months"] = _seasonal_months(rr.json().get("monthly") or {})
            out.pop("months_error", None)
            break
        out["months_error"] = (f"Open-Meteo seasonal answered {rr.status_code}" if rr is not None else "Open-Meteo seasonal could not be reached")
    data["ahead"] = out
    _write(f, data)
    return data


def _seasonal_months(m: dict) -> list[dict]:
    """Open-Meteo's monthly block -> [{month, rain, temp, rain_anom, temp_anom}]; keys may carry a model suffix
    (precipitation_mean_ecmwf_seas5_ensemble_mean), and several of one kind are averaged. The seasonal API calls the
    monthly rain total precipitation_mean (checked live 2026-12-17); precipitation_sum is read too, in case."""
    times = [str(t)[:7] for t in m.get("time") or []]

    def pick(prefix: str, skip: str = "") -> list:
        cols = [v for k, v in m.items() if k.startswith(prefix) and (not skip or skip not in k) and isinstance(v, list)]
        out = []
        for i in range(len(times)):
            vals = [c[i] for c in cols if i < len(c) and c[i] is not None]
            out.append(sum(vals) / len(vals) if vals else None)
        return out

    rain, temp = pick("precipitation_mean"), pick("temperature_2m_mean")
    if all(v is None for v in rain):
        rain = pick("precipitation_sum")
    ranom, tanom = pick("precipitation_anomaly"), pick("temperature_2m_anomaly")
    return [{"month": t, "rain": rain[i], "temp": temp[i], "rain_anom": ranom[i], "temp_anom": tanom[i]} for i, t in enumerate(times)]


def weather_ahead(rid: str, data: dict | None = None, today: date | None = None) -> dict | None:
    """The outlook in plain figures: rain in the next 16 days against the 1991-2020 normal for those days, the
    temperature against normal, and each coming month's rain (% of normal) and temperature (°C against normal)."""
    if data is None:
        f, day = _weather_file(rid), today or date.today()
        return _until_changed(("ahead", rid), (day, str(f), _stamp(f)), lambda: weather_ahead(rid, _read(f, {}), day))  # type: ignore[return-value]
    ah = data.get("ahead")
    if not ah:
        return None
    normal, base_years, base = _rain_base(data)
    nt = data.get("normal_temp") or data.get("early_temp")
    ntemp = _series(nt, "temp") if nt else {}

    def same_days(series: dict, days: list[date], agg) -> float | None:
        per = []
        for yr in sorted({*range(NORMAL_YEARS[0], NORMAL_YEARS[1] + 1), *base_years}):
            vals = []
            for d in days:
                try:
                    dd = d.replace(year=yr)
                except ValueError:
                    continue
                if dd in series:
                    vals.append(series[dd])
            if len(vals) >= len(days) * 0.8:
                per.append(agg(vals) * (len(days) / len(vals) if agg is sum else 1))
        return sum(per) / len(per) if per else None

    out: dict = {"fetched": ah.get("fetched"), "error": "; ".join(x for x in (ah.get("days_error"), ah.get("months_error")) if x) or None, "base": base or None}
    dd = ah.get("days") or {}
    days = [date.fromisoformat(t) for t in dd.get("time") or []]
    rain = [v for v in dd.get("rain") or [] if v is not None]
    temps = [v for v in dd.get("temp") or [] if v is not None]
    if days and rain:
        usual = same_days(normal, days, sum) if normal else None
        mean_t = sum(temps) / len(temps) if temps else None
        usual_t = same_days(ntemp, days, lambda v: sum(v) / len(v)) if ntemp else None
        out["next"] = {"from": days[0].isoformat(), "to": days[-1].isoformat(), "days": len(days), "rain_mm": round(sum(rain)),
                       "usual_mm": round(usual) if usual is not None else None,
                       "rain_pct": round(sum(rain) / usual * 100) if usual else None,
                       "temp": round(mean_t, 1) if mean_t is not None else None,
                       "temp_diff": round(mean_t - usual_t, 1) if mean_t is not None and usual_t is not None else None,
                       "daily": [{"day": t.isoformat(), "rain": r, "temp": tt} for t, r, tt in zip(days, dd.get("rain") or [], dd.get("temp") or [], strict=False)]}
    months = []
    this_month = (today or date.today()).strftime("%Y-%m")
    for m in ah.get("months") or []:
        if m["month"] < this_month:
            continue
        y, mo = int(m["month"][:4]), int(m["month"][5:7])
        nm = {}
        for d, v in normal.items():
            if d.month == mo:
                nm[d.year] = nm.get(d.year, 0.0) + v
        usual = (sum(nm.values()) / len(nm)) if nm else None
        if m.get("rain_anom") is not None and m.get("rain") is not None:
            usual = m["rain"] - m["rain_anom"]  # the model's own normal: fairer than ERA5's
        tvals = [v for d, v in ntemp.items() if d.month == mo]
        temp_diff = m.get("temp_anom")
        if temp_diff is None and m.get("temp") is not None and tvals:
            temp_diff = m["temp"] - sum(tvals) / len(tvals)
        months.append({"month": m["month"], "rain_mm": round(m["rain"]) if m.get("rain") is not None else None,
                       "usual_mm": round(usual) if usual is not None else None,
                       "rain_pct": round(m["rain"] / usual * 100) if usual and m.get("rain") is not None else None,
                       "temp_diff": round(temp_diff, 1) if temp_diff is not None else None,
                       "own_normal": m.get("rain_anom") is not None})
    out["months"] = months[:6]
    out["words"] = ahead_words(out)
    return out


def ahead_words(o: dict) -> str:
    bits = []
    n = o.get("next")
    if n and n.get("rain_pct") is not None:
        how = "much drier than" if n["rain_pct"] < 50 else "drier than" if n["rain_pct"] < 80 else "wetter than" if n["rain_pct"] > 125 else "about"
        bits.append(f"Next {n['days']} days: {n['rain_mm']} mm of rain expected, {how} usual ({n['rain_pct']}%)"
                    + (f", {abs(n['temp_diff'])} °C {'warmer' if n['temp_diff'] > 0 else 'cooler'} than normal" if n.get("temp_diff") not in (None, 0) else "") + ".")
    ms = [m for m in o.get("months") or [] if m.get("rain_pct") is not None][:3]
    if ms:
        dry = [m for m in ms if m["rain_pct"] < 80]
        wet = [m for m in ms if m["rain_pct"] > 125]
        if len(dry) >= 2:
            bits.append("The seasonal outlook leans dry for the coming months.")
        elif len(wet) >= 2:
            bits.append("The seasonal outlook leans wet for the coming months.")
        else:
            bits.append("The seasonal outlook shows no strong lean in rain for the coming months.")
    return " ".join(bits)


# ----------------------------------------------------------------------------- climate since 1950
CLIMATE_FROM = 1950
CLIMATE_BASE = (1951, 1980)


def _climate_file(rid: str) -> Path:
    return _dir() / f"climate-{rid}.json"


def _climate_years(rid: str, days: list, temps: list, rains: list, today: date | None = None) -> dict:
    """Adds the whole years in a daily block to the region's yearly climate figures."""
    last_full = (today or date.today()).year - 1
    f = _climate_file(rid)
    data = _read(f, {})
    years = data.get("years") or {}
    acc: dict[int, list] = {}
    for i, d in enumerate(days):
        yr = int(d[:4])
        if yr > last_full:
            continue
        a = acc.setdefault(yr, [0.0, 0, 0.0, 0])
        if i < len(temps) and temps[i] is not None:
            a[0] += temps[i]
            a[1] += 1
        if i < len(rains) and rains[i] is not None:
            a[2] += rains[i]
            a[3] += 1
    for yr, (t, nt, rn, nr) in acc.items():
        if nt >= 330:
            years[str(yr)] = {"temp": round(t / nt, 2), "rain_mm": round(rn * 365 / nr) if nr >= 330 else None}
    data = {"years": dict(sorted(years.items())), "fetched": datetime.now(UTC).isoformat(timespec="seconds")}
    _write(f, data)
    return data


def climate_refresh(rid: str, get: Get | None = None, today: date | None = None, backfill: bool = True) -> dict:
    """Yearly mean temperature and rain at the region's weather point since 1950 (Open-Meteo, ERA5), kept as yearly
    figures only: the year just ended once a year, and (backfill) the years before the first one held, back to 1950.
    New regions get 1991 on from their first weather request, so the backfill is the only long request left."""
    get = get or _get
    today = today or _utc_day()
    data = _read(_climate_file(rid), {})
    last_full = today.year - 1
    have = {int(k) for k in (data.get("years") or {})}
    r = region(rid)
    lon, lat = r["point"]
    if have and max(have) < last_full:
        dd = _daily(lon, lat, date(max(have) + 1, 1, 1), date(last_full, 12, 31), "temperature_2m_mean,precipitation_sum", get)
        data = _climate_years(rid, dd.get("time") or [], dd.get("temperature_2m_mean") or [], dd.get("precipitation_sum") or [], today)
        have = {int(k) for k in data.get("years") or {}}
    if not backfill or (have and min(have) <= CLIMATE_FROM):
        return data
    end = date(min(have) - 1, 12, 31) if have else date(last_full, 12, 31)
    dd = _daily(lon, lat, date(CLIMATE_FROM, 1, 1), end, "temperature_2m_mean,precipitation_sum", get)
    return _climate_years(rid, dd.get("time") or [], dd.get("temperature_2m_mean") or [], dd.get("precipitation_sum") or [], today)


def climate(rid: str) -> dict | None:
    """Each year's temperature against the 1951-1980 average, the warming per decade since 1980, and yearly rain."""
    data = _read(_climate_file(rid), {})
    ys = {int(k): v for k, v in (data.get("years") or {}).items()}
    base = [v["temp"] for y, v in ys.items() if CLIMATE_BASE[0] <= y <= CLIMATE_BASE[1]]
    if len(base) < 20:
        return None
    b = sum(base) / len(base)
    rows = [{"year": y, "temp_diff": round(v["temp"] - b, 2), "rain_mm": v.get("rain_mm")} for y, v in sorted(ys.items())]
    recent = [(r["year"], r["temp_diff"]) for r in rows if r["year"] >= 1980]
    per_decade = None
    if len(recent) >= 20:
        n = len(recent)
        mx = sum(x for x, _ in recent) / n
        my = sum(y for _, y in recent) / n
        per_decade = round(10 * sum((x - mx) * (y - my) for x, y in recent) / sum((x - mx) ** 2 for x, _ in recent), 2)
    last10 = [r["temp_diff"] for r in rows[-10:]]
    rain_base = [r["rain_mm"] for r in rows if CLIMATE_BASE[0] <= r["year"] <= CLIMATE_BASE[1] and r["rain_mm"] is not None]
    rain_recent = [r["rain_mm"] for r in rows[-10:] if r["rain_mm"] is not None]
    return {"rows": rows, "base": list(CLIMATE_BASE), "base_temp": round(b, 1), "per_decade": per_decade,
            "last10_diff": round(sum(last10) / len(last10), 2) if last10 else None,
            "rain_change_pct": round((sum(rain_recent) / len(rain_recent)) / (sum(rain_base) / len(rain_base)) * 100 - 100)
            if rain_base and rain_recent else None}


def judge_against_rain(sig: dict, w: dict | None) -> dict:
    """Agrees, differs or can't say: browning with little rain agrees; browning with normal rain differs."""
    if not w or w.get("rain_pct") is None or sig.get("verdict") not in ("browner", "greener", "usual"):
        return {"check": None, "check_words": None}
    p = w["rain_pct"]
    rain = f"rain in the last {RAIN_DAYS} days was {p}% of normal ({w['rain_mm']} mm against {w['normal_mm']} mm in {w.get('base') or '1991-2020'})"
    soil = f"; {w['soil_words']}" if w.get("soil_words") else ""
    v = sig["verdict"]
    if v == "browner":
        verdict = "agrees" if p < 80 else "differs" if p >= 90 else "unclear"
        why = {"agrees": "Agrees: ", "differs": "Differs: browning although ", "unclear": "Unclear: "}[verdict]
    elif v == "greener":
        verdict = "agrees" if p > 120 else "differs" if p <= 80 else "unclear"
        why = {"agrees": "Agrees: ", "differs": "Differs: greener although ", "unclear": "Unclear: "}[verdict]
    else:
        watered = sig.get("id") in IRRIGATED
        verdict = "differs" if p < 50 and not watered else "agrees"
        why = ("Differs: fields look usual although " if verdict == "differs" else
               "Agrees (most fields here are watered, so they can stay green in a dry spell): " if watered and p < 50 else "Agrees: ")
    return {"check": verdict, "check_words": f"{why}{rain}{soil}."}


def overview(today: date | None = None, settings: dict | None = None) -> dict:
    """Every region's signal with its rain check, as the Regions tab shows them."""
    from worldmodel_api import sathome  # it imports this module, so only here

    rows = []
    for r in active(settings):
        sig = signal(r["id"], today)
        w = weather_check(r["id"])
        rows.append({**sig, "group": r["group"], "grows": r["grows"], "irrigated": r["id"] in IRRIGATED, "tree_crop": r["id"] in TREE_CROPS,
                     "country_name": country_name(r["country"]), "season": season(r, sig.get("line"), today), "crops": [{"id": c, "name": crop_name(c)} for c in sathome.REGION_SECTORS.get(r["id"], ())],
                     "pct": {**key_pct(sig, w), "rain_next": ((weather_ahead(r["id"], today=today) or {}).get("next") or {}).get("rain_pct")},
                     "weather": w, **judge_against_rain(sig, w)})
    summary = world_summary(rows)
    try:  # each crop's long-term price forecasts, and which way the season leans against them
        from worldmodel_api import priceoutlook

        o = priceoutlook.outlook()
        for c in summary["by_crop"]:
            c["outlook"] = priceoutlook.relate(c, o)
    except Exception as exc:  # noqa: BLE001 - the summary stands without it
        log.warning("regionwatch: price outlook: %s", exc)
    try:  # USDA's world production forecast per crop
        from worldmodel_api import usdapsd

        psd = usdapsd._read()
        for c in summary["by_crop"]:
            c["usda"] = usdapsd.world(c["crop"], psd)
        summary["usda"] = usdapsd.state()
    except Exception as exc:  # noqa: BLE001 - the summary stands without it
        log.warning("regionwatch: usda summary: %s", exc)
    use = om_use()
    pace = {"every_days": _STATE.get("every_days"), "backlog": _STATE.get("backlog"), "weather_used": round(use["used"]),
            "weather_budget": _OM["budget"], "weather_stopped": bool(use.get("stopped")),
            "rain_checks": {"have": sum(bool(r["weather"]) for r in rows), "of": len(rows)}}
    try:
        from worldmodel_api import quiet

        s_ = settings if settings is not None else local.load_settings()
        pace["round"] = quiet.round_words(s_, "region signals")
        pace["filling"] = bool(s_.get("region_fill_daytime", True)) and bool((pace.get("backlog") or {}).get("unread"))
    except Exception as exc:  # noqa: BLE001
        log.warning("regionwatch: round words: %s", exc)
    return {"regions": rows, "groups": list(GROUPS), "summary": summary, "working": _STATE.get("working"), "pace": pace,
            "attribution": ATTRIBUTION}


def country_name(iso3: str) -> str:
    try:
        from worldmodel_contract import catalogue

        e = catalogue.entities().get(iso3)
        return (e.short_name or e.name) if e else iso3
    except Exception:  # noqa: BLE001
        return iso3


def crop_name(cid: str) -> str:
    try:
        from worldmodel_contract import sectors as sec

        return (sec.sector(cid) or {}).get("name", cid.replace("_", " "))
    except Exception:  # noqa: BLE001
        return cid.replace("_", " ")


def key_pct(sig: dict, w: dict | None) -> dict:
    """The few percentages shown beside a region's chart: greenness against usual, the share of sample fields well
    below and well above their usual, and rain in the last 60 days against normal."""
    n = sig.get("fields_read") or 0
    usual, diff = sig.get("usual"), sig.get("diff")
    return {"vs_usual": round(diff / usual * 100) if usual and diff is not None and usual >= OFF_SEASON else None,
            "below": round(sig.get("below", 0) / n * 100) if n >= 4 else None,
            "above": round(sig.get("above", 0) / n * 100) if n >= 4 else None,
            "rain": (w or {}).get("rain_pct")}


SUMMARY_CROPS = ("wheat", "maize", "rice", "soybeans", "cotton", "veg_oils", "palm_oil", "sugar", "coffee", "cocoa", "dairy", "beef")
DRY_PCT, WET_PCT = 60, 140


def world_summary(rows: list[dict]) -> dict:
    """The whole set of regions in a few lines: how many are browner or greener than usual, which ones,
    how that splits by continent and by crop, how many had a dry or wet spell, and one world line (the
    typical region's greenness against its own usual, every ten days)."""
    from worldmodel_api import sathome  # it imports this module, so only here

    names = {}
    try:
        from worldmodel_contract import sectors as sec

        names = {c: (sec.sector(c) or {}).get("name", c.replace("_", " ")) for c in SUMMARY_CROPS}
    except Exception:  # noqa: BLE001
        names = {c: c.replace("_", " ") for c in SUMMARY_CROPS}

    def kind(r: dict) -> str:
        return r.get("verdict") or "waiting"

    counts = {k: 0 for k in ("browner", "greener", "usual", "off_season", "waiting")}
    for r in rows:
        counts[kind(r)] = counts.get(kind(r), 0) + 1
    judged = counts["browner"] + counts["greener"] + counts["usual"]
    by_group = []
    for g in GROUPS:
        rs = [r for r in rows if r.get("group") == g]
        if rs:
            c = {k: sum(1 for r in rs if kind(r) == k) for k in counts}
            by_group.append({"group": g, "n": len(rs), **c,
                             "browner_names": [r["name"] for r in rs if kind(r) == "browner"],
                             "greener_names": [r["name"] for r in rs if kind(r) == "greener"]})
    by_crop = []
    for crop in SUMMARY_CROPS:
        rs = [r for r in rows if crop in sathome.REGION_SECTORS.get(r["id"], ())]
        if rs:
            by_crop.append({"crop": crop, "name": names.get(crop, crop), "n": len(rs), **{k: sum(1 for r in rs if kind(r) == k) for k in counts},
                            "regions": [{"id": r["id"], "name": r["name"], "verdict": r.get("verdict")} for r in rs]})
    rain = [r for r in rows if (r.get("weather") or {}).get("rain_pct") is not None]
    dry = [r["name"] for r in rain if r["weather"]["rain_pct"] < DRY_PCT]
    wet = [r["name"] for r in rain if r["weather"]["rain_pct"] > WET_PCT]
    dry_brown = [r["name"] for r in rows if kind(r) == "browner" and r.get("check") == "agrees"]
    # the world line: in each ten-day step, the middle of every region's (greenness - middle of its usual band)
    def anomaly(rs: list[dict]) -> list[dict]:
        steps: dict[str, list[float]] = {}
        for r in rs:
            for p in r.get("line") or []:
                if p.get("ndvi") is not None and p.get("low") is not None and p.get("high") is not None:
                    steps.setdefault(p["day"], []).append(p["ndvi"] - (p["low"] + p["high"]) / 2)
        return [{"day": d, "diff": round(median(v), 3), "n": len(v), "below": sum(1 for x in v if x < 0)} for d, v in sorted(steps.items())]

    line = anomaly(rows)
    for g in by_group:
        g["line"] = anomaly([r for r in rows if r.get("group") == g["group"]])
    for c in by_crop:
        ids = {x["id"] for x in c["regions"]}
        c["line"] = anomaly([r for r in rows if r["id"] in ids])
    words = []
    if judged:
        words.append(f"Of the {judged} regions with enough clear pictures, {counts['browner']} look browner than usual and {counts['greener']} greener; "
                     f"the rest are usual for the date.")
    if counts["off_season"]:
        words.append(f"{counts['off_season']} {'is' if counts['off_season'] == 1 else 'are'} off season (fields bare as usual)"
                     + (f", {counts['waiting']} still being read." if counts["waiting"] else "."))
    elif counts["waiting"]:
        words.append(f"{counts['waiting']} {'is' if counts['waiting'] == 1 else 'are'} still being read.")
    if rain:
        words.append(f"{len(dry)} of {len(rain)} had under {DRY_PCT}% of their usual rain in the last {RAIN_DAYS} days, {len(wet)} over {WET_PCT}%.")
    if dry_brown:
        words.append(f"Browner with a dry spell behind it (the surest sign of stress): {', '.join(dry_brown)}.")
    hit = [c for c in by_crop if c["browner"] and c["browner"] >= max(2, c["n"] // 3)]
    if hit:
        words.append("Crops with several regions browner than usual: " + "; ".join(f"{c['name']} ({c['browner']} of {c['n']})" for c in hit) + ".")
    return {"counts": counts, "judged": judged, "total": len(rows), "by_group": by_group, "by_crop": by_crop,
            "dry": dry, "wet": wet, "rain_known": len(rain), "dry_brown": dry_brown, "line": line, "words": words}


def detail(rid: str) -> dict:
    d = _samples_seen().get(rid) or {}
    sig = signal(rid)
    w = weather_check(rid)
    fields = []
    for f in d.get("fields", []):
        fl = fieldwatch.flags(list(fieldwatch.readings(f["id"]).get("rows", {}).values()))
        fields.append({k: f[k] for k in ("id", "name", "lon", "lat", "kind", "picked")} | {"geometry": f["geometry"],
                      "latest": fl["line"][-1] if fl["line"] else None, "clear": fl["clear"]})
    r = region(rid)
    return {**sig, "group": r["group"], "grows": r["grows"], "irrigated": rid in IRRIGATED, "tree_crop": rid in TREE_CROPS, "weather": w, **judge_against_rain(sig, w),
            "samples": fields, "swaps": d.get("swaps", [])[::-1], "rain_months": rain_months(rid), "climate": climate(rid),
            "weather_ahead": weather_ahead(rid), "years": years_layered(rid), "season": season(r, sig.get("line")),
            "guess_check": guess_check(rid),
            "usda": _usda(rid, r),
            "attribution": ATTRIBUTION}


def _usda(rid: str, r: dict) -> list[dict]:
    try:
        from worldmodel_api import sathome, usdapsd

        return usdapsd.for_region(r["country"], list(sathome.REGION_SECTORS.get(rid, ())), region=rid)
    except Exception as exc:  # noqa: BLE001
        log.warning("regionwatch: usda %s: %s", rid, exc)
        return []


# ----------------------------------------------------------------------------- homes consented (Stats NZ)
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")


def _consents_file() -> Path:
    return _dir() / "consents.json"


def consents() -> dict:
    """{"release": "September 2026", "fetched": ..., "dwellings": {district: {"YYYY-MM": n}}}"""
    return _read(_consents_file(), {})


def latest_release_zip(get: Get | None = None, today: date | None = None) -> tuple[str, str] | None:
    """(month name and year, zip URL) of the newest Building consents issued release found."""
    get = get or _get
    today = today or date.today()
    y, m = today.year, today.month
    for _ in range(5):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        r = get(STATSNZ_RELEASE.format(month=MONTHS[m - 1], year=y), None)
        if getattr(r, "status_code", 0) != 200:
            continue
        text = r.text.replace("\\/", "/")  # the links sit in the page's JSON as well as (sometimes) in plain links
        hrefs = re.findall(r'((?:https://www\.stats\.govt\.nz)?/assets/[^"&\s]*?/building-consents-issued-[a-z]+-\d{4}\.zip)', text, flags=re.I)
        u = hrefs[0] if hrefs else (f"/assets/Uploads/Building-consents-issued/Building-consents-issued-{MONTHS[m - 1].title()}-{y}/Download-data/"
                                    f"building-consents-issued-{MONTHS[m - 1]}-{y}.zip")
        return f"{MONTHS[m - 1].title()} {y}", (u if u.startswith("http") else STATSNZ_SITE + u)
    return None


DWELLINGS = re.compile(r",Dwelling units,New,Number,")


def read_consents_zip(raw: bytes) -> dict[str, dict[str, int]]:
    """New dwelling units consented per territorial authority per month from the release zip."""
    out: dict[str, dict[str, int]] = {}
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        name = next((n for n in z.namelist() if "territorial authority" in n.lower() and "monthly" in n.lower()), None)
        if not name:
            raise ValueError("no 'Building consents by territorial authority (Monthly)' file in the download")
        with z.open(name) as f:
            text = io.TextIOWrapper(f, encoding="utf-8-sig", newline="")
            head = next(csv.reader([text.readline()]))
            col = {h.strip(): i for i, h in enumerate(head)}
            need = ("Period", "Data_value", "Series_title_1", "Series_title_2", "Series_title_3", "Series_title_4")
            if any(k not in col for k in need):
                raise ValueError(f"unexpected columns in {name}: {', '.join(head[:14])}")
            for line in text:
                if not DWELLINGS.search(line):
                    continue
                row = next(csv.reader([line]))
                if row[col["Series_title_2"]] != "Dwelling units" or row[col["Series_title_3"]] != "New" or row[col["Series_title_4"]] != "Number":
                    continue
                per = row[col["Period"]]
                try:
                    yr, mo = per.split(".")
                    v = float(row[col["Data_value"]])
                except ValueError:
                    continue
                out.setdefault(row[col["Series_title_1"]], {})[f"{yr}-{int(mo):02d}"] = int(round(v))
    return out


def consents_refresh(get: Get | None = None, today: date | None = None) -> dict:
    """Downloads the newest Stats NZ release (about 25 MB) when it is newer than the one kept."""
    get = get or _get
    have = consents()
    found = latest_release_zip(get, today)
    if not found:
        raise RuntimeError("no Building consents issued release found on stats.govt.nz in the last five months")
    release, url = found
    if have.get("release") == release:
        return have
    r = get(url, None)
    if getattr(r, "status_code", 0) != 200:
        raise RuntimeError(f"Stats NZ answered {getattr(r, 'status_code', '?')} for the consents download")
    data = {"release": release, "url": url, "fetched": datetime.now(UTC).isoformat(timespec="seconds"),
            "dwellings": read_consents_zip(r.content)}
    _write(_consents_file(), data)
    return data


def _growth_file() -> Path:
    return _dir() / "growth.json"


def growth_refresh(area_fn=None) -> dict:
    """Built-up hectares per year in each growth area (from the yearly maps; slow the first time)."""
    from worldmodel_api import landwatch

    area_fn = area_fn or landwatch.area
    out = _read(_growth_file(), {})
    for g in GROWTH:
        key = g["district"]
        if key in out and out[key].get("last_year") == landwatch._years()[-1]:
            continue
        try:
            res = area_fn(*g["box"])
        except Exception as exc:  # noqa: BLE001 - the next area goes on
            log.warning("regionwatch: growth %s: %s", key, exc)
            continue
        out[key] = {"years": res["years"], "last_year": res["years"][-1]["year"], "worked_out": res.get("worked_out")}
        try:  # also kept where Buildings and land keeps its areas, so the patches show on the map
            p = landwatch._result_path([round(v, 3) for v in g["box"]])
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(res), encoding="utf-8")
        except OSError:
            pass
        _write(_growth_file(), out)
    return out


def consents_check() -> dict:
    """Each growth area: built-up land added in the last two yearly maps against new homes consented
    in the district in the two years before the last map."""
    cons = consents()
    growth = _read(_growth_file(), {})
    rows = []
    for g in GROWTH:
        gr = growth.get(g["district"])
        dw = (cons.get("dwellings") or {}).get(g["district"])
        row = {"district": g["district"], "area": g["area"], "box": g["box"], "check": None}
        if gr and len(gr["years"]) >= 3:
            ys = gr["years"]
            a, b = ys[-3], ys[-1]
            row.update(built_from=a["year"], built_to=b["year"], built_added_ha=round(b["built_ha"] - a["built_ha"], 1))
            if dw:
                y0, y1 = a["year"], b["year"] - 1
                n = sum(v for k, v in dw.items() if y0 <= int(k[:4]) <= y1)
                months = sum(1 for k in dw if y0 <= int(k[:4]) <= y1)
                row.update(homes=n, homes_from=y0, homes_to=y1, months=months)
                if n > 0 and months >= 20:
                    m2 = row["built_added_ha"] * 10_000 / n
                    row["m2_per_home"] = round(m2)
                    lo, hi = HOME_M2
                    if lo <= m2 <= hi:
                        row.update(check="agrees", words=f"About {round(m2):,} m² of new built-up land per home consented, within the usual {lo:,} to {hi:,} m².")
                    elif m2 > hi:
                        row.update(check="differs", words=f"{round(m2):,} m² of new built-up land per home consented: more land built on than the homes explain "
                                                         "(big sheds, warehouses, roads, or a subdivision not yet consented?).")
                    else:
                        row.update(check="differs", words=f"Only {max(0, round(m2)):,} m² of new built-up land per home consented: homes without new land "
                                                         "(infill and apartments, building elsewhere in the district, or the maps missed it?).")
        rows.append(row)
    return {"rows": rows, "release": cons.get("release"), "fetched": cons.get("fetched"),
            "attribution": "Homes consented: Stats NZ Building consents issued (CC BY 4.0); built-up land: Esri, Impact Observatory and Microsoft 10 m land cover"}


# ----------------------------------------------------------------------------- the background work
_BUSY = threading.Lock()
_STATE: dict = {"working": None}


def check_every(settings: dict | None = None, backlog: float = 0.0) -> float:
    """Days before a sample field is read again: the setting (7 by default), stretched while part of the fields
    still wait for their first reading (backlog = that share, 0 to 1), up to BACKLOG_STRETCH more, so the first
    readings catch up; back to the setting once they have."""
    lo, hi = CHECK_DAYS_RANGE
    try:
        base = max(lo, min(hi, float((settings or {}).get("region_check_days", CHECK_DAYS))))
    except (TypeError, ValueError):
        base = CHECK_DAYS
    return round(base * (1 + BACKLOG_STRETCH * max(0.0, min(1.0, backlog))), 1)


def _spread(fid: str) -> float:
    """A field's own fixed extra wait in days (0 to SPREAD_HOURS), from its id."""
    return int(hashlib.md5(fid.encode()).hexdigest()[:6], 16) % (SPREAD_HOURS * 60) / (24 * 60)


def backlog() -> dict:
    """Sample fields never read against all of them."""
    fields = [f for d in _samples_seen().values() for f in d.get("fields", [])]
    unread = sum(1 for f in fields if not fieldwatch.readings(f["id"]).get("checked"))
    return {"fields": len(fields), "unread": unread, "share": unread / len(fields) if fields else 0.0}


def due_samples(every_days: float = CHECK_DAYS) -> list[tuple[str, dict]]:
    """Fields due a reading: never-read fields first, taken in turn from each region (one from each, then the next
    one from each) so every region gets its first few fields early; then re-reads, each field after every_days plus
    its own spread."""
    def due(f: dict) -> bool:
        return fieldwatch.due(f, every_days=every_days + _spread(f["id"]))
    per = [[(rid, f) for f in d.get("fields", []) if due(f)] for rid, d in _samples_seen().items()]
    out = []
    for k in range(max((len(p) for p in per), default=0)):
        out += [p[k] for p in per if k < len(p)]
    out.sort(key=lambda t: 0 if not fieldwatch.readings(t[1]["id"]).get("checked") else 1)  # stable: first readings first
    return out


def _weather_fails() -> Path:
    return _dir() / "weather-fails.json"


def _weather_order(regions: list[dict]) -> list[dict]:
    """Core regions first, so a short allowance goes where it helps most; a region whose long request failed goes
    behind the others, the longest ago first, so it cannot use up every day's allowance."""
    fails = _read(_weather_fails(), {})
    return sorted(regions, key=lambda r: (fails.get(r["id"]) or "", 0 if r.get("core") else 1))


def work_once(settings: dict, pause: float = 0.3, fields_minutes: float | None = None,
              step_aside: Callable[[], None] | None = None) -> None:
    """One round. Weather first (cheap once a region has its history, and kept within the day's Open-Meteo
    allowance), then picking sample fields and reading the due ones for at most FIELDS_MINUTES, then the
    USDA, price-forecast and Stats NZ downloads. Whatever is left waits for the next round. `step_aside` is
    called before each region's fields (the timed rounds: it waits while someone uses the app, quiet.py)."""
    if not settings.get("watch_regions", True):
        return
    regions = active(settings)
    want = want_samples(settings)
    try:
        _OM["budget"] = max(0, int(settings.get("region_weather_budget", OM_BUDGET)))
    except (TypeError, ValueError):
        _OM["budget"] = OM_BUDGET
    # 1. the weather, cheapest and most useful first, so the day's allowance goes round: every region's newest rain
    # and outlook (2 or 3 calls each); then the years since 2015 for regions without a rain check; then the 1991-2014
    # normals; then the climate years back to 1950. The long ones stop at the first that does not fit the allowance.
    put_off = 0
    order = _weather_order(regions)

    def ask(words: str, r: dict, step: Callable[[str], object], long: bool = False) -> bool:
        """One weather ask; False when it was left for later."""
        nonlocal put_off
        _STATE["working"] = f"{words} for {r['name']}"
        try:
            step(r["id"])
        except Deferred:
            put_off += 1
            return False
        except Exception as exc:  # noqa: BLE001
            log.warning("regionwatch: %s, %s: %s", words, r["id"], exc)
            if long:  # one that times out has its cost counted: the others go first next time
                _write(_weather_fails(), {**_read(_weather_fails(), {}), r["id"]: datetime.now(UTC).isoformat(timespec="seconds")})
        return True

    for r in order:
        if _held(r["id"])[0]:
            ask("rain and soil moisture", r, weather_refresh)
            ask("last year's weather", r, lambda rid: climate_refresh(rid, backfill=False))
        if settings.get("region_forecasts", True):
            ask("the weather outlook", r, outlook_refresh)
        time.sleep(pause)
    for words, step, missing in (
            ("rain and soil moisture since 2015", weather_refresh, lambda rid: not _held(rid)[0]),
            ("the 1991-2020 normals", normals_refresh, lambda rid: _held(rid) == (True, False)),
            (f"climate since {CLIMATE_FROM}", climate_refresh, lambda rid: _held(rid)[1])):
        if not all(ask(words, r, step, long=True) for r in order if missing(r["id"])):
            break
    if put_off:
        log.info("regionwatch: %s weather asks left for later (Open-Meteo allowance %s a day)", put_off, _OM["budget"])
    # 2. sample fields: land checks and picking (at most PREP_MINUTES), then reading within the round's time
    prep_until = time.time() + 60 * PREP_MINUTES
    for r in regions:
        if step_aside:
            step_aside()
        if time.time() > prep_until:
            break
        _STATE["working"] = f"checking land use under the sample fields in {r['name']}"
        try:
            land_check(r["id"])
        except Exception as exc:  # noqa: BLE001
            log.warning("regionwatch: land check %s: %s", r["id"], exc)
        d = samples().get(r["id"]) or {}
        short = len(d.get("fields", [])) < want
        if short and (d.get("tried", 0) < len(candidates(r["box"])) or d.get("rules", 1) < PICK_RULES):
            _STATE["working"] = f"picking sample fields in {r['name']}"
            try:
                pick_samples(r["id"], want=want)
            except Exception as exc:  # noqa: BLE001
                log.warning("regionwatch: picking %s: %s", r["id"], exc)
    ids = {r["id"] for r in regions}
    bl = backlog()
    every = check_every(settings, bl["share"])
    _STATE["every_days"], _STATE["backlog"] = every, bl
    stop_at = time.time() + 60 * (FIELDS_MINUTES if fields_minutes is None else fields_minutes)
    for rid, f in due_samples(every):
        if time.time() > stop_at:
            break
        if rid not in ids:
            continue
        if step_aside:
            step_aside()
        _STATE["working"] = f"reading {f['name']}"
        try:
            fieldwatch.check_field(f, pause=pause, this_bin=THIS_BIN, past_bin=PAST_BIN, workers=READ_WORKERS)
        except Exception as exc:  # noqa: BLE001 - the next field goes on
            log.warning("regionwatch: %s: %s", f["name"], exc)
            data = fieldwatch.readings(f["id"])
            data["error"] = str(exc)[:200]
            data["checked"] = datetime.now(UTC).isoformat(timespec="seconds")  # tried again next round, not straight away
            fieldwatch._readings_file(f["id"]).write_text(json.dumps(data), encoding="utf-8")
    # 3. the slower downloads, each on its own clock
    if settings.get("region_forecasts", True):
        _STATE["working"] = "USDA production forecasts"
        try:
            from worldmodel_api import usdapsd

            usdapsd.refresh()
        except Exception as exc:  # noqa: BLE001
            log.warning("regionwatch: usda: %s", exc)
    if settings.get("price_outlook_fetch", True):
        _STATE["working"] = "long-term price forecasts (OECD-FAO)"
        try:
            from worldmodel_api import priceoutlook

            priceoutlook.refresh()
        except Exception as exc:  # noqa: BLE001
            log.warning("regionwatch: price outlook: %s", exc)
    if settings.get("watch_consents", True):
        _STATE["working"] = "homes consented (Stats NZ)"
        try:
            consents_refresh()
        except Exception as exc:  # noqa: BLE001
            log.warning("regionwatch: consents: %s", exc)
        if settings.get("watch_buildings", True):
            _STATE["working"] = "built-up land in growth areas"
            growth_refresh()


def filling_in(s: dict) -> bool:
    """Fields still wait for their first reading, and the setting lets their rounds run in the day."""
    if not s.get("region_fill_daytime", True) or not s.get("watch_regions", True):
        return False
    try:
        return backlog()["unread"] > 0
    except Exception:  # noqa: BLE001
        return False


def run_now(settings: Callable[[], dict], by_hand: bool = True) -> bool:
    """A round on a thread of its own. A timed one (by_hand False) steps aside while someone uses the app."""
    if not _BUSY.acquire(blocking=False):
        return False

    def work() -> None:
        try:
            work_once(settings(), step_aside=None if by_hand else (lambda: quiet.pause_if_busy(settings, "region signals")))
        finally:
            _STATE["working"] = None
            _BUSY.release()
            fieldwatch._new_finds()

    threading.Thread(target=work, daemon=True, name="regionwatch").start()
    return True


def start(settings: Callable[[], dict], first_wait: float = 600, every: float = ROUND_EVERY) -> None:
    """Works through the regions every few hours while the app runs."""
    def loop() -> None:
        time.sleep(first_wait)
        while True:
            filling = filling_in(settings())
            # waits for a quiet moment in quiet hours (quiet.py); while fields wait for their first reading, any
            # quiet moment will do, so new regions fill in within days rather than weeks of nights
            quiet.wait_turn(settings, "region signals", "idle" if filling else "night")
            if filling:
                quiet.mark_ran("region signals")  # idle work is not marked by quiet.py; the page's "last started" and the night count need it
            try:
                run_now(settings, by_hand=False)
            except Exception as exc:  # noqa: BLE001
                log.warning("regionwatch: %s", exc)
            time.sleep(FIRST_EVERY if filling_in(settings()) else every)

    threading.Thread(target=loop, daemon=True, name="regionwatch-timer").start()
