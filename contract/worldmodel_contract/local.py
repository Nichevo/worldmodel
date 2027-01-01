"""The local data folder, as both sides see it: user settings, disk use and the refresh log.

The pipeline writes raw downloads, vintages, builds and the refresh log; the app
writes only user files (settings, layouts, history) under user/. Both need the
same answers to "where is everything, how big is it, what are the limits", so
those live here rather than in either side.

    <home>/raw/        source files as downloaded         (pipeline)
    <home>/vintages/   normalised Parquet per vintage     (pipeline)
    <home>/warehouse/  builds, reports, refresh_log.jsonl (pipeline)
    <home>/media/      pictures and page caches           (app: Wikipedia pages fetched on demand)
    <home>/user/       settings, layouts, history         (app)

home is WORLDMODEL_HOME, else a WORLDMODEL_WAREHOUSE that names a folder, else ./var.
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

GB = 1024 ** 3

# Every user setting with its default. The app's Settings page edits these; the
# pipeline reads the storage limits. Unknown keys in the file are ignored.
SETTINGS: dict[str, object] = {
    "click_mode": "popup",          # "popup": click opens a popup, shift-click selects; "select": click selects, double-click opens
    "hover_sparkline": True,         # small trend line in the map tooltip
    "popup_tabs": True,              # popups get a tab per indicator shown in the panels
    "side_panel": True,              # the pinboard down the right of the map page
    "map_key": "card",               # map page: the key as a card on the map that folds away ("card") or rows under the map ("below")
    "map_key_folded": False,         # map page: new maps open with the key folded to its chip
    "map_toolbar_float": False,      # compact map page: a map panel's toolbar floats over the map and shrinks to a label when the pointer leaves
    "disk_limit_gb": 200.0,          # the whole data folder
    "pictures_limit_gb": 2.0,        # media/ (pictures, cached pages)
    "basemap_limit_gb": 20.0,        # basemap/ (the local map files)
    "storage_warn_pct": 80,          # storage limits: a warning (banner, Data status, refresh report) from this share of a limit ...
    "storage_critical_pct": 95,      # ... and a stronger one from this share
    "drive_free_warn_gb": 20.0,      # warn when the drive the data folder is on has less free than this (stronger below a quarter of it; 0: never)
    "expiry_warn_days": 7,           # warn this many days before saved data (planes, ships, schedules, news, history, backups) first reaches the age it is deleted at (0: never)
    "map_centre": "pacific",         # world maps open centred on the Pacific (New Zealand near the middle) or on "atlantic" (Europe and Africa)
    "base_map": "online",            # map detail under the colours: "online" (OpenFreeMap), "local" (map files on this PC) or "plain"
    "basemap_regions": "nzl",        # countries the local map file holds in full detail (street level)
    "basemap_world_zoom": 8,         # how far the local world file goes (6 big towns and motorways ... 10 small towns and most roads)
    "basemap_region_zoom": 15,       # how far the full-detail countries go (15 = every street and building)
    "numbeo_daily": 20,              # single-page Numbeo fetches per day, all countries together
    "wikipedia_countries_daily": 20,
    "wikipedia_cities_daily": 10,
    "wikipedia_empires_daily": 20,   # Long history: Wikipedia pages for empires, dynasties and voyages, fetched when opened
    "wikipedia_background": True,    # fetch pages not yet opened, a few an hour, within half the daily limit
    "history_paused": False,
    "history_retention_days": 0,     # 0 keeps history forever
    "problem_banner": True,          # a banner on every page while a refresh problem is open
    "todo_badge": "new",             # the number on the Data menu: "new" (To do items since you last opened To do), "all" or "off"
    "events_on_charts": True,        # dated events as lines and bands on line charts of up to three countries
    "profile_charts": "",            # indicator ids charted on country pages, in order ("" = the standard set)
    "profile_cards_hidden": "",      # country page cards switched off (debt, housing, cities...)
    "profile_saved": {},             # named country page set-ups: name -> {charts, hidden}
    "profile_tab": "overview",       # the tab a country page opens on: overview (key figures, map, news and what changed) or everything (the whole page)
    "profile_chart_size": "small",   # a country page's charts: small (many to a row; pressing one opens it large) or full
    "timeline_view": "strip",        # a country's Timeline: strip (lanes on one line of years) or list (newest first)
    "money_unit": "usd",             # money figures in usd (as stored), nzd (each year's NZ$ per US$) or ppp (fair-price dollars)
    "money_per_person": False,       # money totals (GDP, trade, debt...) divided by population
    "favourites": [],                # pages you starred: [{"name", "href"}] in your order, at most 60 (Mine menu)
    "nav_favourites": True,          # favourites on the menu bar too, beside Map and Briefing, as many as fit
    "colour_safe": False,            # chart colours and red-to-green scales that work for red-green colour blindness
    "text_size": "normal",           # every page's text: normal, large or larger
    "page_width": "wide",            # how wide pages may spread: narrow (1,280 px as before), wide (up to 1,800 px) or whole (the whole window)
    "page_widths": {},               # page key (such as cities, or entity-item for every country page) -> narrow | wide | whole, from the width button
    "lan_view_only": False,          # other devices on your network can look but not change anything (this PC is unchanged)
    "profile_average": "",           # a group (oecd, g20, world...) whose average joins a country page's rate charts
    "show_estimates": True,          # our estimates where a source has no value (marked: dotted line, hollow dot, hatching, ≈ est.); off shows sourced values only
    "projections_on_charts": True,   # years after the last estimate (UN projections and the like) on charts
    "year_strips": True,             # indicator drop-downs show each indicator's years: history, forecasts, how many countries
    "sure_marks": "disagree",        # "how sure" marks beside figures: "disagree" (only where sources disagree or the kind of number is disputed), "all" (also a green dot on solid figures) or "off"
    "sure_band": True,               # charts that show one source shade the range between all sources where they differ
    "sure_map_hatch": True,          # coloured maps hatch countries whose figure is disputed
    "chart_end_labels": True,        # line charts name each line at its end, with its latest value, instead of a legend
    "chart_values": True,            # bar charts write their values on the bars
    "scatter_lens": True,            # bubble charts open with the lens: a circle you drag over crowded dots, listing the countries under it
    "chart_findings": True,          # chart titles lead with what the chart shows ("lowest since 1960")
    "event_labels": True,            # event bands carry their name on the chart, not only on hover
    "shocks_compare": True,          # charts with event bands offer "Compare these": the events lined up at their start
    "shocks_found": False,           # Compare the shocks also draws big moves the app finds itself (dashed grey lines)
    "event_kinds": "recession,crisis,coup,conflict,disaster,sport,notable,episode,user",  # kinds shown on charts
    "disaster_min_deaths": 100,      # smaller disasters and epidemics stay off the charts (still listed)
    "transport_min_deaths": 10,      # air, sea and rail accidents with fewer deaths stay off the charts and Events page
    "party_colours": False,          # country page charts coloured by the party in government
    "party_office": "government",    # whose party: the head of "government" (a prime minister) or of "state"
    "ranks_top_n": 10,               # Ranks panels show this many lines unless the panel says otherwise (0 = all)
    "forecast_horizon": 10,          # years the Forecast button on charts looks ahead
    "forecast_ranges": "80+95",      # ranges drawn around a forecast: "80+95", "80" or "none"
    "forecast_official": True,       # with Forecast on, also draw each forecaster's own projections (IMF, OECD, World Bank)
    "forecast_scores_keep": True,    # after each refresh, save the app's forecasts of the moment and score them as figures come in (Forecasts > Track record)
    "calls_hide_weak": True,         # Forecasts > Coming up and the Briefing leave out calls graded no better than a simple guess
    "event_forecasts_live": True,    # once a day while the app runs, read NASA's fires and USGS's quakes for the fire and aftershock forecasts (off: those two stop)
    "warning_signals_save": True,    # while the app runs, save GPS jamming, military planes, internet outages (IODA) and news counts per country and day, for early-warning forecasts later
    "calls_briefing": True,          # the Briefing shows what the app expects this month and what came due this week
    "forecast_backtest_years": 3,    # Forecasts > Track record: years of weekly flu and RSV forecasts made again from the past and scored
    "forecast_yearly_max": 200,      # yearly figures whose forecasts are kept and scored for every country: the headline 8, then those covering the most countries
    "forecast_backtest_wide": True,  # after the main back-tests, back-test those other yearly figures too in the background (a minute or so each)
    "forecast_guards": True,         # check each forecast before it is kept (units slips, stale figures, chances out of 0-100%) and hold back any that fail
    "forecast_recalibrate": True,    # correct chance models from their own back-test when that made them better calibrated (else raw chances, kept within 2-98%)
    "calls_teams": True,             # team calls: one best guess per question from the app, the IMF/OECD/World Bank, ViEWS and the NY Fed, weighted by their records
    "trouble_revisions": True,       # keep every Trouble ahead call that moves, not only the first of each month (off: changes inside a month are not kept)
    "trouble_backcast": True,        # Trouble ahead lines start years back with today's model run on past months, dotted (off: from the first real call)
    "trouble_news": True,            # list news and events around each change in a Trouble ahead forecast (off: only the model's inputs)
    "trouble_min_change": 3,         # smallest move in a chance, in percentage points, marked on Trouble ahead (deaths: a quarter)
    "pressures_on": True,            # Wars > What comes before fighting, the country card and the checks (off: none of them, and no pressure inputs in forecasts)
    "stress_parts": "all",           # Stress now: all (20 parts in five groups, with the pressures) or original (the first six: fighting, protests, outages, travel advice, news, CrisisWatch)
    "drought_fetch": True,           # drought indices (Copernicus ERA5 with a free key, else SPEIbase saved by hand): off leaves drought out everywhere
    "cds_wait_minutes": 10,          # minutes a refresh watches the Copernicus queue before moving on; requests still queued are collected by a later refresh
    "heat_fetch": True,              # monthly temperature against usual (Copernicus ERA5, same key): off leaves heat out everywhere
    "food_prices_fetch": True,       # WFP market prices of staples and fuel (HDX): off leaves local food and fuel prices out
    "epr_fetch": True,               # Ethnic Power Relations (groups shut out of power): off leaves that condition out
    "pressures_from": 1989,          # first year of drought and heat kept (each earlier year is about 40 MB)
    "pressures_in_forecast": "better",  # better: only pressures that make the fighting forecast's back-test better; all; none (show only)
    "research_links": True,          # "Research" notes on forecasts, scores, cycles, map keys, stories and the research library (off: none shown)
    "research_check": True,          # monthly OpenAlex check of the studies: citation counts, newer free copies, broken links (off: typed-in links only)
    "places_fetch": True,            # refresh fetches metro and rail, universities and companies from Wikidata (every 4 weeks)
    "map_hospital_beds": 200,        # the Hospitals map layer shows hospitals with at least this many beds
    "map_newsdesk_min": 0,           # the Newsdesk stories map layer shows stories with at least this Newsdesk score (0-100)
    "map_news_window": "24h",        # how far back the map's news layers (Newsdesk stories, News watch, war updates) reach: 6h, 24h, 3d or 7d
    "map_newsdesk_hidden": "",       # Newsdesk themes the map layer leaves out (conflict, economy ...), comma separated
    "map_quake_min": 4.5,            # the Earthquakes map layer shows quakes of at least this magnitude (3 only around New Zealand)
    "map_hospitals_unsized": False,  # ... and also well-known hospitals with no bed count in Wikidata
    "map_hospitals_all": True,       # the Hospitals layer shows every hospital from every list (the two above apply when off)
    "map_city_card": True,           # a city dot on the main map opens a short card first, with a button to its page
    "map_place_icons": True,         # ports, airports, hospitals, universities, bases and power plants get a symbol (anchor, plane, cross ...) in their dot once zoomed in a little
    "map_site_outlines": True,       # ... and zoomed in, their grounds as the map detail draws them tinted in the layer's colour (airports, hospitals, universities, bases; ports from nearby industrial land)
    "map_real_size": False,          # ... and zoomed in close, are drawn about as big as the place really is (runway length, beds, ship calls), over the site
    # Lists whose hospitals the map shows, as worldmodel_contract.health SOURCES keys (lower case, so the
    # comma-list check keeps them; the 1st version's names were lower-cased and "Official lists" dropped).
    "map_hospital_sources": "wikidata,osm,overture,national",
    "map_hospital_kinds": "hospital",  # likely kinds the map shows: hospital, unsure, clinic (likely hospitals only at first)
    "map_ships_hidden": "",   # ship kinds the map's Ships layer leaves out (cargo, tanker ...), comma separated
    "map_planes_hidden": "",  # plane types the map's Planes layer leaves out (airliner, light ...), comma separated
    "map_landuse_hidden": "",  # kinds the map's "Land use (from the map)" layer leaves out (homes, shops, farms ...), comma separated
    "map_cameras_hidden": "",  # camera kinds and owners the map's Cameras layer leaves out (traffic, beach, caltrans, windy, offline ...), comma separated
    "hospitals_osm_fetch": True,     # refresh fetches OpenStreetMap's hospitals (healthsites.io on HDX, every 3 months) and hospital counts
    "hospitals_overture_fetch": True,  # refresh reads Overture's hospitals for the countries below (every 6 months)
    "hospitals_overture_countries": "",  # three-letter codes, comma separated; empty: the countries in contract health.py
    "hospitals_overture_confidence": 0.7,  # Overture places below this confidence (0-1) are left out
    "hospitals_national_fetch": True,  # refresh fetches official lists (Brazil CNES, WHO Africa) and reads your own lists
    # Long history
    "history_borders_fetch": True,   # refresh fetches Cliopatria's borders of states and empires (46 MB, twice a year)
    "history_series_fetch": True,    # refresh fetches long-run figures through Our World in Data (every three months)
    "history_events_fetch": True,    # refresh fetches wars, battles, epidemics... (Wikidata, monthly) and NOAA's hazards
    "history_event_min_links": 5,    # events shown: those with articles in at least this many Wikipedias
    "history_events_on_charts": True,  # events far back as marks on the long charts
    "map_history_year": 1700,
    "map_month": "",                 # the month the Map's alliances, borders of the time and sea ice show ("YYYY-MM"; "" = the latest)
    "map_blocs": "nato",             # the groups the Map's Alliances and blocs layer shows (first filled, the rest outlined)
    "map_ties_entity": "NZL",        # the country the Map's "Lines from a country" layer starts from
    "map_ties_kind": "allies",       # ... and what it draws: fighting, allies, rivals, buys, sells, bases or missiles
    "map_tour": True,                # the main map offers a tour of today's stories and the current wars
    "map_style_default": "light",    # the style new map panels open with: "light" (the app's own), "deep" (Deep Water) or "signal"        # the year the Map's "World in year" layer shows (it has its own slider)
    "history_map_groups": "war,built,belief,city",  # what the World-in-year maps mark: war, built, belief, city, disaster
    "history_map_window": 25,        # ... from this many years either side of the year shown
    "history_map_labels": 10,        # ... with names written on the best-known this many (the rest on hover)
    "history_map_rulers": True,      # ... with the rulers of the biggest states that year under the map
    "history_map_rulers_most": 6,    # ... this many states
    "history_map_places": True,      # ... with castles, forts, palaces, pā and historic places standing that year
    "history_map_nations": True,     # ... with about 20 typed-in North American nations (Comanche, Cherokee, Lakota...) beside Cliopatria's states
    "history_map_undated": False,    # ... and also the ones with no known building year (most of the NZ Heritage List), drawn faint
    "historic_places_fetch": True,   # refresh fetches castles, forts, palaces, China's protected sites, pā and the NZ Heritage List from Wikidata (monthly, about 70 MB)
    "historic_sites_fetch": True,    # refresh reads their outlines and visiting details from OpenStreetMap (Overpass, 10-degree squares, NZ first)
    "historic_min_links": 3,         # castles and palaces shown outside New Zealand: those with articles in at least this many Wikipedias
    "historic_photos": True,         # a historic place's card fetches its dated photos from Wikimedia Commons when opened (kept 30 days)
    "ohm_states_fetch": True,        # refresh reads OpenHistoricalMap's list of countries and empires with exact dates (one query, about 14 MB, monthly)
    "history_ohm": True,             # history maps draw OpenHistoricalMap's border lines for the year (online tiles, nothing stored)
    "history_ohm_inner": "zoom",     # ... and the provinces and states inside countries: "zoom" (from zoom 4), "always" or "off"
    "history_ohm_date": "month",     # ... at the month bar's month when it shows ("month"), else 1 July of the year ("july")
    "history_ohm_where": "both",      # ... on the Map's Then mode and World in year ("both") or Then mode only ("then")
    "history_border_source": "both", # history maps' borders: "both" (Cliopatria colours + OpenHistoricalMap lines), "cliopatria" or "ohm"
    "peoples_fetch": True,           # refresh reads where peoples and cultures lived, one world map a century (historical-basemaps, about 35 MB, twice a year)
    "roman_roads_fetch": True,       # refresh reads the roads of the Roman Empire (Itiner-e, 78 MB, yearly)
    "history_map_peoples": True,     # history maps draw peoples and cultures where no state's borders are recorded
    "history_map_voyages": True,     # the Trade routes layer draws the ten great voyages too, around their years
    "seshat_military_fetch": True,   # refresh reads which states had which weapons (Seshat's public API, about 70 pages, twice a year)
    "history_map_weapons": False,    # World map by year opens coloured by each state's weapons (else by empire)
    "history_keep_today": False,     # the Map's history mode (Then) keeps today's layers (planes, ships, news...) on instead of putting them aside
    "history_here": True,            # the Map's history mode shows the History here card for the area in view
    "history_here_tab": "overview",  # ... opened at this tab
    "pack_nz": True,                 # refresh fetches the New Zealand pack (RBNZ, MBIE energy, elections, justice)
    "holidays_fetch": True,          # refresh reads public holidays from Nager.Date (about 240 small requests every 90 days)
    "crisiswatch_fetch": True,       # refresh reads CrisisWatch (one month's page at a time, a few seconds apart)
    "crisiswatch_backfill": 12,      # older CrisisWatch months filled in per refresh, back to 2003 (0 = only the latest)
    "scrape_gap_seconds": 6,         # seconds between web pages read by the scraping tools; longer runs wait longer (see worldmodel_data.scrape)
    "voting_compare": "USA,CHN,RUS,eu",  # who a country's UN votes are compared with on its Voting card
    # Relationship scan (after each refresh): which figures move together, which comes first
    "relations_scan": True,          # look for relationships after each refresh (and once after update.bat)
    "relations_only_new": True,      # skip the scan when nothing changed; else re-test only pairs with a changed figure
    "relations_indicators": "on",    # "on": the indicators switched on (about 120, some 7,000 pairs); "all": every one (overnight)
    "relations_min_countries": 30,   # a pair needs this many countries with data for both
    "relations_min_years": 10,       # and this many years of changes in each of those countries
    "relations_max_minutes": 15,     # stop and keep what is done after this long
    "relations_fdr": 0.05,           # share of reported pairs allowed to be chance finds (false discovery rate)
    # Sectors: one industry across the globe (trade from CEPII BACI, about 2 GB a year)
    "sectors_trade_fetch": True,     # refresh downloads BACI trade by product (every four months)
    "sectors_trade_from": 2005,      # first year of trade kept (BACI starts in 1995; earlier years make the warehouse bigger)
    "sectors_hidden": "",            # sectors left off the Sectors page, comma-separated ids
    # Climate
    "climate_fetch": True,           # refresh fetches the climate sources (temperatures, gases, storms, alerts, projections)
    "climate_storms_from": 1980,     # first year of storm tracks kept on the map (IBTrACS starts in 1980 in this file)
    "climate_live_map": True,        # the Climate page's storms map asks GDACS for the storms, floods and fires happening now
    "hazards_live": True,            # the map's fires, heatwave and coral bleaching layers read NASA, Open-Meteo and NOAA when on
    "weather_warnings": True,        # the map's Weather warnings now layer reads MetService's warnings and the WMO's list of every country's, every 15 minutes while on
    "weather_warnings_min": "severe",  # ... warnings from other countries at or above this: "moderate", "severe" or "extreme" (New Zealand's are all shown)
    # Weather (app/api weather.py): forecast maps from NOAA GFS, rain radar, satellite clouds, click-for-forecast
    "weather_maps": True,            # the map's weather layers read NOAA, RainViewer, NASA and Open-Meteo while one is on
    "weather_detail": "0p50",        # forecast map grid: "1p00" (about 17 MB for 7 days), "0p50" (about 75 MB), "0p25" (about 300 MB)
    "weather_days": 7,               # forecast days downloaded for the maps (3-hourly steps)
    "weather_point": "open_meteo",   # click-for-forecast and city Forecast cards: "open_meteo" or "met_norway" (yr.no)
    "weather_model": "gfs",          # forecast maps from "gfs" (NOAA) or "ecmwf" (ECMWF IFS open data, about 170 MB a run)
    "weather_waves": True,           # Waves and Swell map layers download NOAA's wave model while one is on (about 120 MB a run)
    "weather_air": True,             # Air quality layer and the forecast card's air line read Open-Meteo (CAMS)
    "weather_skill": True,           # record 8 models' forecasts for 77 cities every 6 h and score them (Forecast accuracy)
    # Nature and pollution (connectors/nature.py)
    "nature_zones_fetch": True,          # refresh reads the Köppen-Geiger climate zones once (a 1 GB zip, about 20 MB kept)
    "nature_climate_extras_fetch": True,  # Berkeley Earth temperatures, PSMSL tide gauges, ND-GAIN adaptation index
    "nature_pollution_fetch": True,      # UN SDG water, wastewater and protected key areas (every three months)
    "nature_species_fetch": True,        # invasive species (GRIIS), IUCN Red List and EPPO pests (the last two need keys)
    "nature_protected_fetch": True,      # WDPA protected areas (900 MB twice a year, about 150 MB kept)
    # Transport, tourism and networks (connectors/transport.py, tourism.py, networks.py)
    "transport_ports_fetch": True,       # IMF PortWatch ports, chokepoints and port calls (weekly), World Port Index, shipping lanes
    "port_goods_fetch": True,            # goods by port: Stats NZ, Eurostat, UK DfT, US Census (key), Australia BITRE (monthly)
    "port_weather_fetch": True,          # daily gusts, rain and waves at ports from 2019 (Open-Meteo history; filled a few years of ports a day)
    "port_weather_ports": 100,           # how many ports get weather: your key countries' ports first, then the world's busiest
    "port_strikes_acled": True,          # port strikes found in ACLED (dock and port workers' strikes and protests near a port)
    "risk_watch": True,                  # Transport > Sea and Port pressure: Sea lane watch and Port watch (status, 30-day chance, impact)
    "risk_watch_forecast": True,         # Port watch reads Open-Meteo's 7-day forecast for ports with weather history (a few calls, kept 3 hours)
    "strike_watch": True,                # Port pressure > Strike watch: port labour agreements ending and a rough chance of a strike
    "transport_air_fetch": True,         # OurAirports and Eurostat airport passengers and freight
    "transport_waterways_fetch": True,   # inland waterways (US network, OpenStreetMap for Europe and big rivers) and Eurostat river freight
    "tourism_fetch": True,               # UNESCO World Heritage sites
    "rivers_fetch": True,                # HydroRIVERS rivers and HydroBASINS basins (about 700 MB once, roughly 300 MB kept)
    "railways_fetch": True,              # Natural Earth railways (about 40 MB once a year)
    "natural_earth_fetch": True,         # Natural Earth extras: names, peaks, lakes, ice, roads, ferries, disputed areas... (about 85 MB once a year)
    "rail_freight_fetch": True,          # Australia's freight trains by rail segment (NFDH, about 15 MB every three months)
    "us_fetch": True,                    # US states and counties: Census, BEA, FRED, BLS, FHFA, MIT, County Health Rankings, EIA
    "cables_fetch": True,                # TeleGeography undersea cables (each cable's details read a few at a time)
    "sea_borders_fetch": True,           # Marine Regions economic zone lines (twice a year) and VATSIM flight region outlines (every three months)
    "undersea_names_fetch": True,        # GEBCO gazetteer of undersea feature names (seamounts, ridges, trenches; about 2 MB twice a year)
    "timezones_fetch": True,             # time zone outlines (timezone-boundary-builder, about 50 MB twice a year)
    "borders_then_fetch": True,          # CShapes 2.0 country borders 1886-2019 (about 26 MB once a year)
    "first_peoples_fetch": True,         # First peoples: US land cessions 1784-1894, D-PLACE peoples, US reservations and Canada's reserves (about 40 MB once a year)
    "native_land_fetch": True,           # Native Land Digital territories, languages and treaties (needs NATIVE_LAND_API_KEY; about 60 MB a month)
    "sea_ice_map_fetch": True,           # NSIDC monthly sea ice outlines (about 2,300 small files once, then two a month)
    "power_fetch": True,                 # WRI power plants (a 10 MB file twice a year) and gridfinder power lines (700 MB once), EIA refineries (a few MB every three months)
    "power_sites_fetch": True,           # power plant grounds from OpenStreetMap (Overpass, 40 squares a month, ten seconds apart)
    "datacentres_fetch": True,           # data centres from OpenStreetMap (one Overpass query a year)
    "energy_flows_fetch": True,          # UN energy statistics for every country (about 100 MB, every three months) and Eurostat power trade
    "grid_now": True,                    # Grid now cards (NZ, Australia, Great Britain, US): read live only while a card is open
    "econ_more_fetch": True,             # more economic figures: OECD prices, money, labour, households, national accounts, wages, taxes; BIS central bank assets and credit; Eurostat vacancies; FRED US; World Bank governance; Tax Foundation; credit ratings (Wikipedia, monthly); ILOSTAT quarterly; MBIE fuel prices; about 100 MB
    "econ_hover_preview": True,          # Economy pages: a figure's recent line shows when the pointer rests on it (off: click only)
    "econ_monthly_fetch": True,          # monthly economic figures: OECD short-term indicators and confidence (weekly), World Bank Global Economic Monitor (every two weeks), Eurostat harmonised prices (weekly), a few tens of MB
    "outlook_fetch": True,               # OECD leading indicators and quarterly GDP (weekly), US yield curve and GDPNow from FRED
    "attention_on": True,                # Wikipedia page views per country (one request per country page opened, one a day for the Briefing)
    "calendar_live": True,               # release dates from the ONS (UK) and ABS (Australia) sites, once a day
    "energy_infrastructure_fetch": True,  # Global Energy Monitor pipelines and LNG terminals (files saved by hand)
    "live_planes": True,                 # the map's Planes now layer asks OpenSky for planes in view (when the layer is on)
    "live_ships": True,                  # the map's Ships now layer (Open Waters AIS; aisstream.io closed 31 Dec 2026)
    "ships_collect": True,               # keep one aisstream connection open while the app runs and save ships' positions (var/live/ships)
    "ships_area": "world",               # where ships are collected: world (the default) or pacific (NZ, Australia, South Pacific)
    "ships_world_every_hours": 6,        # with the Pacific area: also a 10-minute whole-world snapshot this often (0: none)
    "ships_thin": True,                  # map: zoomed out, one ship per small square (the biggest), every ship on zooming in
    "ships_quiet_days": 3,               # map: ships not heard lately drawn faded for up to this many days (0: not drawn)
    "ships_keep_days": 30,               # days of saved ship positions kept (older days deleted)
    "openwaters_ships": True,            # also take ships from Open Waters AIS (no key): fills the Gulf, Arabian Sea and other gaps
    "openwaters_areas": "gaps",          # gaps: the areas aisstream hears badly every few minutes, plus a small map view; view: the map view only
    "openwaters_every_minutes": 5,       # minutes between asks for the gap areas (one request a second, about 12 each time)
    "openwaters_history": True,          # fill in collected ships' past positions and port calls from Open Waters' history
    "openwaters_history_per_day": 200,   # ... at most this many ships a day (one a minute)
    "openwaters_history_days": 30,       # ... going back this many days (Open Waters keeps about a year)
    "openwaters_history_nz": True,       # ... ships of any kind in New Zealand waters first (every 3 days)
    "ship_size_by_length": True,         # map: ship shapes drawn bigger for longer ships (their AIS length)
    "ship_schedules": True,              # cargo ships: keep each ETA and port call, and say whether a ship is on time (Live > Schedules)
    "port_lists_fetch": True,            # ... read the ports' arrival lists every hour (Auckland, Tauranga, NSW ports, Melbourne, Singapore with a key)
    "carrier_schedules": True,           # ... ask the lines' schedules (Maersk, Hapag-Lloyd, CMA CGM) when their free keys are set
    "schedules_keep_days": 90,           # days of ETA history, port calls and bookings kept
    "ship_services": True,               # cargo ships: learn liner services (loops of ports) from the port calls seen, and fill gaps with estimates (Live > Services)
    "services_keep_days": 1095,          # days of port calls kept for learning services (much longer than the schedules)
    "planes_collect": True,              # save every plane OpenSky sends the map (var/live/planes) for the time slider, tracks and table
    "routes_flown": True,                # once a day, OpenSky's list of every flight the day before (12 asks; needs its API client for the full list): routes on the map, a plane's recent flights, airport busy hours
    "routes_long_flights": True,         # also ask each busy-hours airport for its day's departures and arrivals (2 asks an airport a day): flights over two hours, nearly all international ones, are not in OpenSky's list of every flight
    "routes_keep_days": 730,             # days of routes flown kept (about 1-2 MB a day)
    "inferred_schedules": True,          # work out timetables from flights seen (airport card), for airports whose timetables aren't published where we can read them
    "inferred_countries": "CHN",         # ... countries whose airports are learned and asked for more (three-letter codes, comma separated)
    "inferred_asks_day": 100,            # ... extra OpenSky asks a day for those airports' arrivals and departures (0: only the flights already in the daily list)
    "plane_colour_by": "kind",           # map: planes coloured by kind, height, speed or climb (climbing, level, descending)
    "plane_path_by_height": True,        # map: a clicked plane's path coloured by its height along the way
    "plane_photos": True,                # a clicked plane's photos (planespotters.net, then Wikimedia Commons by registration)
    "planes_world": True,                # also ask OpenSky for the whole world in the background (every 60 min, 5 with an API client; skipped when credits run low) and save it
    "planes_types": True,                # download the free aircraft database (~9 MB a month) for each plane's type, registration and flag
    "planes_logos": True,                # airline logos beside airliners (fetched once per airline from GitHub, kept in var/live/planes/logos)
    "planes_badges": True,               # flags (and airline logos on airliners) beside planes on the map when zoomed in
    "planes_keep_days": 30,              # days of saved plane positions kept (older days deleted)
    "flight_lookups_month": 250,         # plane card: AeroDataBox schedule look-ups a month at most (needs AERODATABOX_API_KEY; 0: off)
    "flight_fares": True,                # plane card: fares seen lately for the plane's route (needs TRAVELPAYOUTS_TOKEN)
    "ship_owners_gfw": True,             # a ship's details ask Global Fishing Watch for owners and registries (needs GFW_API_TOKEN)
    "ship_owners_wikidata": True,        # ... and Wikidata (builder, operator, owner) + Commons photos by IMO number
    "ship_owners_equasis": True,         # ... and show an Equasis link (owners and managers, after signing in)
    "live_cameras": True,                # the map's Cameras layer reads road agencies' public camera lists (and Windy's, with WINDY_WEBCAMS_API_KEY)
    "live_military_planes": True,        # Planes now can show military planes only, from adsb.lol's volunteer receivers (no key)
    "plane_emergencies": True,           # planes squawking 7700, 7600 or 7500 ringed in red on the map and written to var/live/emergencies.jsonl
    "emergency_checks": True,            # ...each one checked with adsb.lol, adsb.lol's emergency lists read every 3 min, routes (adsbdb), OpenSky flight records (API client) and Aviation Herald's front page every 6 h
    "gps_jamming": True,                 # count planes reporting poor GPS accuracy (adsb.lol, every half hour) for the GPS interference layer
    "street_photos": True,               # the map's Street photos layer asks Panoramax (and Mapillary with MAPILLARY_TOKEN) for the small area in view
    "wildlife_live": True,               # the map's Wildlife seen lately layer asks iNaturalist for the area in view (last 48 hours; whales 7 days)
    "wildlife_plants": False,            # ...plants and fungi too (many more dots)
    "satellites_on": True,               # the map's Satellites now layer and the passes card on /space read CelesTrak's orbit elements twice a day
    "satellites_starlink": False,        # ...Starlink too (about 9,000 satellites)
    "satellites_debris": False,          # ...and the debris from the four biggest breakups (several thousand pieces)
    "satellites_all": False,             # ...and every other active satellite (about 15,000 dots with Starlink; a 7 MB list)
    "who_watched_on": True,              # Satellite > Who watched here: passes over a place worked out from the orbit lists, pictures searched on Planetary Computer
    "radio_on": True,                    # the map's World radio layer reads Radio Browser's station list once a week; nothing plays until you press play
    # Congestion (the API's airbusy.py, roads.py, trains.py; Transport > Congestion)
    "airport_hours_fetch": True,         # count each airport's flights by hour once a day (OpenSky flight lists, about 150 airports)
    "airport_hours_world": True,         # ... the world's 100 busiest airports too (not just NZ and the large airports of Australia and the UK)
    "airport_gates_fetch": True,         # count gates and aircraft stands at those airports from OpenStreetMap (Overpass, once a month)
    "airport_delays_fetch": True,        # EUROCONTROL's monthly delay files (Europe, once a week) and the FAA's airport status (US, when asked)
    "city_suburbs_fetch": True,          # city view: read a city's suburbs and their census figures (Stats NZ, ONS) the first time it is opened
    "map_city3d_colour": "orange",       # main map, Cities you can open in 3D: the edges' colour (orange, blue, green, pink or purple)
    "map_city3d_least": 100000,          # ... only cities of this many people or more (New Zealand and Britain, which have suburb figures, always show)
    "map_city3d_names": True,            # ... with their names
    "city_skyline": True,                # city view: read a city's buildings 8 m or taller once (map tiles), so they stand up from far out
    "city_building_kinds": True,         # city view: colour buildings by what they are (Overture Maps' building tiles, read by the browser)
    "road_speeds": True,                 # city view: learn New Zealand's usual road speeds from NZTA's live ones, one week of each kind, then only check
    "road_speeds_every_min": 15,         # ... minutes between reads while a week is being learned (about 1.2 MB each)
    "road_speeds_checks": 4,             # ... random checks a day after that (0: none)
    "cam_counts": True,                  # city view: allow counting vehicles in all of a NZ city's cameras (once started there): a week of each kind, then only checks
    "cam_counts_every_min": 30,          # ... minutes between rounds of the cameras while a week is being learned
    "cam_counts_checks": 4,              # ... random rounds a day after that (0: none)
    "cam_counts_skip_unclear": True,     # ... leave out pictures spoiled by rain or mist on the glass, which would make wet hours look quiet
    "cam_trial": True,                   # city view: allow the camera counting trial (it only runs when started on the page)
    "cam_trial_cameras": 4,              # ... how many NZTA cameras it picks at random in the city
    "cam_trial_hours": 24,               # ... how long it runs
    "cam_trial_every_min": 15,           # ... minutes between pictures of each camera
    "cam_trial_close": True,             # ... look closely: a larger model (62 MB), over the whole picture and nine pieces of it
    "road_counts_fetch": True,           # roadside traffic counts once a week (NZTA, England's WebTRIS, Transport for NSW with its key)
    "road_traffic_live": True,           # the map's Road traffic now layer (TomTom's live tiles with TOMTOM_API_KEY; shown, never saved)
    "trains_live": True,                 # the map's Trains now layer (Auckland, Wellington, Sydney with their free keys), read every 30 seconds
    "trains_collect": True,              # ... keep reading while the app runs and save each train's positions and lateness
    "trains_keep_days": 14,              # days of saved train positions kept (older days deleted)
    # Detail from the OSINT communities (connectors/conflict_events.py, wars.py, outages.py, sanctions_now.py, military.py)
    "conflict_events_fetch": True,       # UCDP located events: the yearly dataset (about 30 MB) and monthly candidate events
    "advisories_on": True,               # travel advisories from NZ SafeTravel, Smartraveller, the FCDO and the US State Department, read once a day
    "advisories_map_by": "nz",           # the map's Travel advisories layer: "nz", "au", "gb", "us" or "strictest" of the four
    "stress_map_by": "score",             # the map's Stress now layer: "score", a group (violence, unrest, money, nature, people) or a part id
    "acled_on": True,                    # ACLED battles, protests and riots (needs a free myACLED account in .env)
    "acled_from_year": 2024,             # the first year of ACLED events read (each year is about 300,000 events)
    "wars_fetch": True,                  # Oryx losses (two pages a day), Ukraine's claimed losses and DeepState's front line (GitHub)
    "oryx_backfill": True,               # fill in Oryx's earlier months from the Internet Archive, a few pages a refresh
    "outages_fetch": True,               # IODA internet outages (every two days) and Cloudflare Radar's (needs a free token)
    "ioda_from_year": 2022,              # the first year of internet outages read
    "sanctions_now_fetch": True,         # OpenSanctions sanctions in force (a 100 MB file once a week, counts and names kept)
    "gfp_fetch": True,                   # Global Firepower military strength: its listing and a few countries' pages a week
    "gfp_pages_per_refresh": 12,         # Global Firepower country pages read per refresh (key countries first)
    # Flu, COVID and other infections (connectors/disease.py; the Disease page)
    "disease_fetch": True,               # WHO FluNet, PHF Science wastewater, UKHSA, US CDC, ECDC, OWID COVID, WHO cases and outbreak news
    # Disease page: draw the flu and RSV season forecast on charts and offer it on the map (each chart can still switch it)
    "disease_forecast": True,
    # Land, cities and trees (connectors/land.py; FAOSTAT land use comes with the sectors' FAOSTAT files)
    "land_history_fetch": True,          # HYDE cropland and grazing land by country back to 1700 (via Our World in Data, once a year)
    "land_cities_fetch": True,           # GHSL urban centres: people, built-up area and outlines of about 11,000 cities (300 MB once a year)
    "pop_grid_fetch": True,              # GHSL population grid: people in every 1 km square, added up for the map's Population grid layer (a few hundred MB once a year)
    "weather_grid_fetch": True,          # ERA5 monthly rain, temperature, snow, soil moisture, wind and humidity on half-degree squares (Copernicus, same key as drought), for the map's Weather by month layer (roughly 3-4 GB kept from 1991)
    "weather_grid_from": 1991,           # first year of those squares fetched (ERA5 goes back to 1940; each year is about 40 MB of downloads)
    "weather_grid_measure": "rain",      # the Weather by month layer shows: rain, temp, snow, sun, soil, wind, humid or drought
    "weather_grid_show": "normal",       # colour its squares by: normal (against the month's 1991-2020 normal) or value
    "farm_grid_fetch": True,             # MapSPAM 2020 crop land + FAO GLW 4 farm animals in 10 km squares, for the map's Crops and animals layer (about 140 MB once a year)
    "land_trees_fetch": True,            # Global Forest Watch tree cover and loss by country; council tree lists (contract land.py COUNCILS)
    "council_trees_overseas": True,      # also Sydney, Melbourne and New York's tree lists (about 900,000 trees)
    "land_nz_fetch": True,               # read the NZ Land Cover Database and MPI forestry files you save by hand
    "land_city_cover": True,             # city land cover worked out from the WorldCover map pictures (on request, a few dozen tiles a city)
    "land_cover_year": "2021",           # WorldCover year for the land cover background and city shares: "2021" or "2020"
    # Spotting (the Satellite page; map layers 8 Land change, 9 Water gained and lost, 0 Spotted by AI)
    "spot_change_source": "lc10",        # Land change layer: "lc10" (Esri 10 m, 2017-2025) or "lcyears" (ESA 300 m, 1992-2020)
    "spot_change_from": 2017,            # Land change layer: the first year
    "spot_change_to": 2025,              # Land change layer: the last year (a change must also hold the year before it)
    "sea_floor_style": "colour",         # Sea floor depth layer: "colour" (GEBCO's colours by depth) or "grey" (shading only)
    "map_worldview": "default",          # Country borders as Natural Earth draws them ("default": who controls the ground) or as a country does ("chn", "ind"...)
    "roads_world": "major",              # Main roads layer at world zoom: "major" highways only, or "all" (slower to pan)
    "spot_water_show": "changes",        # Water layer: "changes" (only water gained, lost or changed) or "all" (also water that stayed)
    "spot_ask_model": "",                # Ask the picture: a model that can see pictures; "" = your biggest one
    "spot_scan_model": "",               # Area scans: "" = your smallest (fastest) model that can see pictures
    "spot_min_sure": 0.6,                # Spotted by AI layer: show what the model was at least this sure of (0 to 1)
    # Satellite watches (Satellite > Dark ships, Disasters and events; map layers Ë, Ì, Í, Î)
    "watch_dark_ships": True,            # radar ship spots (Global Fishing Watch, needs GFW_API_TOKEN) and ships gone silent at sea (from saved ships)
    "watch_optical_ships": False,        # ...also Sentinel-2 optical ship spots (smaller and wooden boats, daylight and clear sky only)
    "watch_dark_hours": 12,              # a ship counts as gone silent after this many hours with nothing heard
    "watch_dark_port_km": 20,            # ...if it was last heard more than this many km from any port
    "watch_disasters": True,             # the Events list and map layer: GDACS orange and red events and Copernicus EMS maps
    "watch_slicks": True,                # possible oil slicks found in radar pictures (SkyTruth Cerulean)
    "watch_buildings": True,             # possible new buildings, buildings gone and new bare ground from the yearly 10 m land cover maps
    "watch_linz_outlines": True,         # NZ buildings per district from LINZ's outlines (needs LINZ_DATA_API_KEY; counted when you ask)
    "watch_fields": True,                # field watch: greenness of your fields from Sentinel-2 (Planetary Computer), read again every few days
    "watch_fields_max": 50,              # at most this many fields
    "watch_fields_days": 5,              # fields are read again after this many days (only while the app is running)
    "watch_regions": True,               # region signals: sample fields per farming region (10 NZ + 122 overseas) read every week, with rain and soil moisture (Open-Meteo)
    "region_forecasts": True,            # for each farming region: the weather outlook (Open-Meteo 16 days and ECMWF seasonal, daily) and USDA production forecasts (weekly) (off: no outlook or USDA figures)
    "price_outlook_fetch": True,         # about once a month, read the OECD-FAO Outlook's 10-year world prices for the farming regions (off: only the typed-in World Bank forecasts show)
    "watch_regions_world": True,         # the 118 extra big farming regions round the world (off: only NZ's 10 and Murray-Darling, Corn Belt, Ukraine, Punjab)
    "region_samples": 20,                # sample fields per farming region (8 to 40); more is steadier but takes longer to read
    "region_fill_daytime": True,         # while sample fields wait for their first reading, region rounds also run in the day whenever nobody is using the app (off: only in quiet hours, so new regions take weeks to fill in)
    "region_check_days": 7,              # each sample field is read again after this many days (5 to 30), stretched up to three times while new fields wait for their first reading
    "region_weather_budget": 4000,       # Open-Meteo calls a day the farming regions may use (free service: 10,000 a day for the whole app; long history requests count as many)
    "watch_consents": True,              # built-up land in NZ growth areas against homes consented (Stats NZ download, about 25 MB a month)
    "watch_plant_heat": True,            # are the plants running: NASA FIRMS hot spots at refineries, LNG terminals and big coal, gas and oil plants, read once a day
    "watch_meetings": True,              # ships meeting at sea and waiting about (Global Fishing Watch events, needs GFW_API_TOKEN), read twice a day
    "watch_night_lights": True,          # night lights (NASA Black Marble, needs EARTHDATA_TOKEN): your places monthly, disasters nightly
    "watch_crop_health": True,           # crop health by province (NOAA Vegetation Health Index, no key), for the main growers, read once a week
    "watch_mines": True,                 # mine activity: bare ground year by year at the biggest mines, New Zealand's and those in your places (Esri 10 m land cover, a few mines every half hour)
    "worth_a_look_count": 5,             # finds on the Briefing's Worth a look card (0 switches it off)
    "sat_places": {},                    # Satellite page, "Near places I watch": your own places, name -> [west, south, east, north]
    "zones_on": True,                    # My zones: zones you draw are checked from satellite pictures on their own timetables
    "zones_full_km": 50,                 # zones up to this wide get pictures at 10 m; wider ones coarser
    "zones_radar": True,                 # a radar picture (through cloud) after three cloudy checks running
    "aerials_on": True,                  # Then and now: national aerial photos (NL, FR, CH, AT, ES, US) and NAIP
    "maxar_on": True,                    # Maxar Open Data: read daily for new releases, shown in Then and now, events and zones
    "lidar_on": True,                    # Laser surveys (NZ, LINZ): list read monthly, map layers and the Laser surveys tab
    "lidar_zones": True,                 # zones in New Zealand get a laser card (worked out once, again when LINZ adds a survey)
    "lidar_places": True,                # the main NZ cities' middles worked out without being asked, when the app is quiet
    "lidar_map_year": "newest",          # laser map layers: the newest survey or the one nearest a year (the Then year bar wins)
    "elevation_peaks_fetch": True,       # Height along a path: names of peaks and passes near the path from OpenStreetMap (one Overpass question per path); off: Natural Earth's big peaks only
    "elevation_lidar": True,             # Height along a path: LINZ laser heights for paths up to 60 km in New Zealand (needs lidar_on); off: the height tiles only
    "bigevents_on": True,                # Big events: new quakes, cyclones, floods, fires and eruptions are gathered into an event screen and checked again (hourly for a day, 6-hourly to a week, daily to 30 days)
    "bigevents_quake_min": 6.0,          # a quake anywhere this big or bigger opens an event on its own
    "bigevents_quake_near_min": 5.0,     # ... or this big within bigevents_near_km of New Zealand or Australia
    "bigevents_near_km": 1500,
    "bigevents_geonet_min": 5.0,         # a GeoNet (New Zealand) quake this big opens an event
    "bigevents_pager": "yellow",         # a USGS PAGER alert this bad or worse opens an event whatever the size (green, yellow, orange, red)
    "bigevents_gdacs": "orange",         # a GDACS alert this bad or worse opens an event (orange or red)
    "bigevents_backfill_days": 14,       # on the first start, events of this many days back are picked up and checked once
    "bigevents_keep_days": 30,           # events are checked until this many days old, then closed (kept, never deleted)
    "bigevents_pictures": True,          # each check looks for new satellite pictures and keeps a small copy of each new pair
    "bigevents_news_search": True,       # each event searches GDELT (65 languages) and Google News for its own news, every 6 hours for two weeks
    "bigevents_guess_place": True,       # an event only the news has named is placed at the town its headline names (OpenStreetMap search)
    "bigevents_notify": False,           # a pop-up from the browser when a new event opens while the app is open
    "watch_forest_alerts": True,         # forest loss alerts and yearly tree cover loss map layers (Global Forest Watch tiles)
    "renewables_fetch": True,            # refresh reads Global Renewables Watch: every solar farm and wind turbine seen from space (about 450 MB)
    "flaring_fetch": True,               # refresh reads the World Bank gas flaring tracker: every flare seen from space and gas flared by country (two Excel files)
    "mines_fetch": True,                 # refresh reads the mining polygons: 44,900 mines outlined from satellite pictures (about 100 MB)
    "big_mines_fetch": True,             # refresh reads named mines by metal (open mine production database, Wikidata) for the Big mines layer and Sectors > Mines
    "fields_fetch": True,                # refresh reads oil and gas fields (Sodir, NSTA, MBIE, Wikidata; GEM when saved) for the Big oil and gas fields layer and Sectors > Fields
    "plants_fetch": True,                # load reads GEM steel and cement plant trackers saved in var\\manual (map layers Steel plants, Cement plants)
    "industry_sites_fetch": True,        # refresh reads steel works, cement works and oil platform grounds from OpenStreetMap (Overpass) for outlines when zoomed in
    # Projects being built (Satellite > Things I watch > Projects being built; contract projects.py)
    "projects_on": True,                 # the projects watch runs while the app runs (off: no checks and nothing added; what is kept stays)
    "projects_per_month": 40,            # new projects added a month once the slow start is over (0 stops adding)
    "projects_paused": False,            # adding new projects paused; the ones watched keep being checked
    "projects_kinds": {},                # kind -> false to leave that kind out (all kinds in by default)
    "projects_rules": {},                # kind -> your own world size rule (key countries and NZ keep their ratio to it)
    "projects_first": "NZL,AUS,GBR,USA", # countries taken first, in this order; then the rest of the world biggest first
    "projects_every": "monthly",         # how often each project is checked: "monthly" or "weekly"
    "projects_review_checks": 6,         # checks after a project looks finished before it is kept as history
    "projects_warn_gb": 10.0,            # warn when the projects' kept pictures pass this many GB (0: never)
    "projects_fetch": True,              # refresh reads the project lists (EIA-860M, UK REPD, Wikidata; GEM and Te Waihanga when saved)
    "projects_osm_fetch": True,          # refresh reads roads, rail, bridges, tunnels, big sites and towers being built from OpenStreetMap (Overpass)
    "shipyards_fetch": True,             # refresh reads shipbuilding figures: UNCTAD ships built and broken up by country, and the monthly output indexes (US, Europe, China)
    "shipyards_osm_fetch": True,         # refresh reads shipyard outlines from OpenStreetMap (Overpass, like the power plant grounds; each square again after a year)
    "shipyards_osm_min_ha": 50,          # OpenStreetMap shipyards at least this big join the watched yards (New Zealand and Australia: any size)
    "shipyards_watch": True,             # each yard checked from radar pictures while the app runs (hulls afloat in the yard, pictures kept)
    "shipyards_every": "monthly",        # how often each yard is checked: "monthly" or "fortnightly"
    "shipyards_new_ships": True,         # ships first heard of inside a yard (from the ships the app collects) listed as possibly new from it
    # Then and now (Satellite page): sharper pictures and pictures from the past (contract thennow.py)
    "sharp_outside_nz": "esri",          # "Satellite (sharp)" background outside New Zealand: "esri" (Esri World Imagery, for looking only) or "eox" (stay at 10 m)
    "sharp_save_maxzoom": 15,            # saved copies of LINZ aerial photos stop at this zoom (15 is about 5 m; closer is read online)
    "timelapse_summers": True,           # timelapse: pick each year's picture from the summer months (fewer clouds and snow, greener land)
    # Predictions and crowd forecasts (connectors/crowd.py; your log in predictions.json)
    "crowd_polymarket": True,            # read Polymarket's questions and prices at each refresh (no account)
    "crowd_metaculus": True,             # read Metaculus questions and the community forecast (needs METACULUS_TOKEN in .env)
    "crowd_manifold": True,              # read Manifold's questions and chances (no account)
    "crowd_comments": True,              # read Metaculus comments on followed and much-discussed questions
    "crowd_mine": True,                  # import your own Metaculus forecasts (and a bot's, with METACULUS_BOT_TOKEN)
    "crowd_categories": "politics,economics,geopolitics,climate,science",  # which questions are read
    "crowd_move_points": 10,             # a move this big (percentage points in a week) counts as a big move and an alert
    "crowd_score_days": 7,               # crowd sites are scored on their chance this many days before a question closed
    "views_fetch": True,                 # ViEWS conflict forecasts by country (monthly, about 5 MB)
    "predictions_on_charts": True,       # your predictions as dots on the charts of the indicator they are about
    "watchlist_on": True,                # check the watchlist after each refresh and show its alerts on the Briefing
    # Maps (Settings > Maps)
    "map_look": "plain",                 # under the country colours: "plain", "relief" (shaded heights and sea depths), "satellite", "sharp" (LINZ aerial photos in NZ, Esri elsewhere), "night" (night lights) or "landcover" (ESA WorldCover)
    "relief_style": "classic",           # "classic" (height colours + shading), "grey" (shading only) or "satellite" (shading over the satellite picture)
    "relief_shading": 0.6,               # how strong the hill shading is (0 to 1)
    "map_colours_over": 0.55,            # how solid the country colours are over relief, satellite or night lights (0 to 1)
    "night_year": "2016",                # night lights: "2016" or "2012" (NASA Black Marble), or "latest" (last night's VIIRS picture)
    "map_3d": False,                     # tilt the map and raise the land (right-drag or Ctrl-drag to tilt)
    "map_3d_exaggeration": 1.5,          # how much the land is raised in 3D
    "plain_map_borders": False,          # country outlines on the world map with "None (plain map)" picked (off: just the base map and layers)
    "map_globe": False,                  # the world map drawn as a globe you can spin (the Globe button on the map) instead of flat
    "globe_space": True,                 # globe: dark space round it, a blue glow, blue land and a dark sea (off: the page's own colours)
    "globe_grid": True,                  # globe: lines of latitude and longitude every 15 degrees
    "map_spike_height": 120,             # spikes (layers drawn as upright spikes): the tallest spike's height in screen pixels
    "map_spike_width": 7,                # spikes: how wide each spike is at its foot, in pixels
    "map_spike_join": "1",               # spikes: points this close add up into one spike where joining fits (fighting, fires): "0" off, "1" or "2" degrees
    "map_spike_scale": "linear",         # spikes: height "linear" (in proportion) or "sqrt" (square root, so small ones show)
    "map_spike_label": True,             # spikes: write the tallest spike's value on it
    "map_tiles": "local_first",          # relief, satellite and night pictures: "local_first" (saved copies, online for the rest) or "online"
    "landuse_nz_ready": True,            # Land use in view: work out all of New Zealand once a month in the background (NZ views answer at once)
    "map_tiles_starter": True,           # download the starter copies once: world relief to zoom 6, NZ relief, satellite and land cover closer, newest night lights
    "land_cover_years_keep": "every5",   # yearly land cover maps saved for the world to zoom 6: "every5" (1992, 1995 ... 2020, about 350 MB), "every" (about 1.5 GB) or "none" (online only)
    "map_true_size": True,               # Map shapes page: true size, equal-area view and cartograms
    "space_fetch": True,                 # Solar system page: asteroids (JPL), mission paths (JPL Horizons), about 50 MB
    "orbit_approaches": True,            # Space > Earth orbit: read CelesTrak SOCRATES' close approach list (about 20 MB) at most once a day, keeping a summary
    "space_values": False,               # Solar system page: Asterank's guessed dollar values for asteroids
    "zones_scenario": "ssp245",          # the emissions path the climate zone maps and city twins use for future periods
    # Internet speeds
    "internet_speeds_fetch": True,     # refresh fetches Ookla's open Speedtest files (quarterly, 200-400 MB each, summed by country then deleted)
    "internet_speeds_from": 2019,      # first year of internet speeds kept (Ookla's open data starts in 2019)
    "internet_speeds_per_refresh": 8,  # Ookla files read in one refresh at most (newest first; older quarters follow at later refreshes)
    # Local AI (Ollama on this PC or another; the app's server talks to it)
    "ai_enabled": True,              # Ask AI buttons, the AI notes page and the highlight menu's Ask AI
    "ollama_url": "http://localhost:11434",
    "ai_model": "",                  # default model; "" = the first one installed
    "ai_model_compare": "",          # the model offered for side-by-side answers; "" = none
    "ai_compare_default": False,     # each question goes to both models unless you take the second off
    "ai_temperature": 0.3,
    "ai_context_tokens": 16384,      # Ollama num_ctx: how much text the model reads at once
    "ai_context_default": "data,description,events,highlight",  # context parts ticked by default
    "ai_search_engine": "brave",     # "brave" (needs BRAVE_API_KEY; can cost money), "searxng" (free, local) or "off"
    "searxng_url": "http://localhost:8080",
    "ai_search_results": 5,          # web results given to the model per question
    "ai_search_default": True,       # Search the web is ticked when the Ask AI box opens
    "ai_research_quotes": True,      # studies from the reading list (research.yaml) that fit the question go to the model to quote
    "ai_steps": True,                # under each answer, steps in the app it points to (open a country, compare, two periods) with Do it / Undo
    "ai_gpu_pause": True,            # another program (such as Forge) can pause the local AI with a file (docs/gpu-pause.md); off ignores it
    "ai_gpu_pause_slim": True,       # while paused, the app also uses less memory (helper stopped, fewer readers, kept answers and database memory let go)
    "api_readers_paused": 1,         # readers left running while paused with ai_gpu_pause_slim on (the others stop and start again after)
    "brave_daily_limit": 30,         # Brave searches a day; 0 = no limit
    "brave_monthly_limit": 0,        # Brave searches a month; 0 = no limit
    "brave_free_monthly": 1000,      # searches the monthly credit covers ($5 at $5 per 1,000)
    "brave_price_per_1000": 5.0,     # US dollars per 1,000 searches past the credit
    "highlight_menu": True,          # selecting text on a page shows Ask AI / Save highlight
    # AI forecaster (Predictions: Ask the AI to forecast; runs only when you click)
    "ai_forecast_runs": 3,           # separate tries per question; the middle answer is kept
    "ai_forecast_rounds": 4,         # forecaster and critic rounds per try at most
    "ai_forecast_web": True,         # search the web once per question (Brave counts against the limit below)
    "ai_forecast_brave_daily": 20,   # Brave searches a day the AI forecaster may use (inside the Local AI limits)
    "ai_forecast_sees_others": False,  # show the AI the app's, experts' and crowd's own forecasts (off keeps it an independent voice)
    # Indicator quality (grades A to D; see worldmodel_contract.quality)
    "quality_show": "B",             # indicator drop-downs list grades up to this: "A", "B", "C", "all" or "starred" (starred ones always show)
    "quality_type": "",              # and only this measure type ("" = all): level, per_person, rate, index, money, count, projection
    "quality_on_titles": False,      # the grade beside each chart's title
    # Markets: exchange rates and storage
    "markets_daily": True,           # refresh fetches daily data (ECB and Fed exchange rates, European gas storage)
    "storage_chart": "clock",        # the Storage page draws a year as a "clock" (round) or as one line per year
    "storage_years": 5,              # years in the band (lowest to highest) and average the current year is set against
    "fx_partners": {},               # country id -> currencies' countries on its Currency card (else its top trading partners)
    # Discover: interesting finds after each refresh, and major news
    "discover_on": True,             # look for finds after each refresh (and once after update.bat)
    "discover_checks": "record,mover,turning,overtake,outlier,disagree,forecast,together,after,revised,opposite",
    "discover_keep": 500,            # finds kept per build, best first
    "distance_key_cities": "Auckland, Sydney, London, Los Angeles, Tokyo, Singapore",  # the city page's Distance to… card (a name, or "Name ISO3" for one country's)
    "discover_key_countries": "NZL,AUS,GBR,USA",  # boosted, and the ones checked for overtakes, revisions and forecasts
    "discover_key_boost": 1.5,       # how much a key country's finds are lifted (1 = not at all)
    "discover_merge": True,          # the same find in several countries shown once, as lines against the world (off: one card per country)
    "discover_tune": True,           # your Interesting / Not interesting ratings lift or sink kinds, categories and tags
    "discover_ai": False,            # a "Why might this be?" button on each card, answered by your local AI (marked as its guess)
    "discover_better": {},           # indicator id -> "higher", "lower" or "neither": your own "better when" for a find's tone
    "news_on": True,                 # the News tab fetches major news (no key needed)
    "news_sources": "wikipedia,gdelt,feeds",  # wikipedia (Current events), gdelt (news counts and spikes), feeds (headlines), reliefweb
    "news_feeds": "rnz,stuff,abc,bbc,guardian",
    "news_reliefweb_app": "",        # ReliefWeb only answers app names it has approved (free: apidoc.reliefweb.int); blank = off
    "news_keep_days": 730,           # how far back news is kept
    "news_every_hours": 6,           # news is fetched again when the News tab is opened this long after the last time
    # Briefing, the map's events and the Layers panel
    "start_page": "briefing_after_refresh",  # what the Map link and the app open on: "briefing_after_refresh", "briefing" or "map"
    "briefing_days": 7,              # the Briefing's "Happening" lane looks back this many days
    "briefing_since_visit": True,    # the Briefing opens on "Since last visit" (what is new since you last opened it)
    "briefing_blocks_hidden": "",    # Briefing blocks left off the front page (stories, big, crisiswatch...); each keeps its place in the full list
    "briefing_lines": 3,             # lines in each block of the Briefing's front page (3, 5 or 8)
    "on_this_day": True,             # the Briefing's On this day card
    "map_hexagons": "auto",          # crowded dot layers as hexagon counts: "auto" (over 2,000 in view), "on" or "off"
    "map_3d_buildings": True,        # with 3D on, buildings stand up when zoomed in on a city (online base map)
    "map_hex_layers": {},            # one layer's own hexagon choice, overriding map_hexagons: layer id -> "auto" | "on" | "off"
    "map_hex_number": {},            # what a layer's hexagons show: layer id -> "count" (how many dots) or "size" (its figure: people, MW...)
    "map_hex_px": 26,                # hexagon size on screen, px across
    "map_hex_from": 2000,            # Automatic hexagons: a layer turns to hexagons above this many dots in view
    "air_change_hours": 1.5,         # How far by air: hours added for each change of plane
    "start_board": "",               # with start_page "board": the board the app opens on
    "records_scope": "key",          # the Records board starts on your key countries ("key") or every country ("all")
    "chart_lines": True,             # a plain-English line under each chart saying what stands out
    "chart_notes": True,             # your notes show as marks on charts
    "github_checks": True,           # the morning note says when GitHub's checks failed on the newest code (asks api.github.com hourly)
    "screen_seconds": 20,            # screen mode shows each panel this many seconds
    "map_open_layers": "wen",        # layers the opening map turns on (letters, see the Layers panel): w CrisisWatch, e events, n news watch words
    "map_remember": "always",        # the Map link opens the map as it was left: "always" (kept in this browser), "visit" (until the browser closes) or "off"
    "map_window": "30d",             # time window for timed map layers (events, earthquakes, storms, news): 7d, 30d, 90d or 1y
    "map_layer_sets": {},            # your own quick sets in the Layers panel: name -> layer letters
    "map_layer_opacity": {},         # how solid each picture layer is (0-1): layer letter -> opacity (Spotting shares 8 and 9); left out = the layer's usual
    "spot_background": "map",        # under the Satellite page's change maps: "map" (as the main map's look) or "satellite"
    "news_watch_words": "assassination,assassinated,coup,protest,protests,riot,riots,uprising,martial law,state of emergency,"
                        "ceasefire,invasion,airstrike,air strike,massacre,hostage,blockade,sanctions,default,impeachment,resigns,"
                        "tsunami,eruption,famine,outbreak",  # news naming one of these words is put on the map, hollow until a dataset confirms it
    "news_watch_outlets": 1,         # how many outlets must report it before a watch-word item shows on the map
    "news_watch_headline": True,     # a watch word counts only in the headline, not in the story's summary
    "news_previews": True,           # opening a news item on the map reads that article's page once for its picture and summary
    "newsdesk_on": True,             # Briefing Top stories + country In the news from Newsdesk (the separate news app), when it is installed
    "newsdesk_url": "http://127.0.0.1:8020",  # Newsdesk's address; its summary file is read when it does not answer
    "newsdesk_folder": "",           # blank: a Newsdesk folder beside the worldmodel folder
    "newsdesk_week": True,           # Briefing > Week: Newsdesk's weekly report (top stories, rising/quiet storylines, its write-up)
    "newsdesk_forecasts": True,      # Predictions: Newsdesk's storyline chances (escalate/calm/end in 30 and 90 days), scored
    "newsdesk_war_updates": True,    # Wars + Fighting map layer: Newsdesk's war updates (unchecked Telegram posts) by country
    "newsdesk_highlights": True,     # Briefing "From the news desk" card, country pages and the Under-covered map layer: Newsdesk's Worth a look
    "newsdesk_upcoming": True,       # Outlook release calendar, Briefing card and country pages: Newsdesk's Coming up items and alerts
    # WORLD Policy Analysis Center on Harvard Dataverse: its guestbook asks who is downloading
    "world_dataverse_fetch": True,   # refresh downloads WORLD's data files every 90 days once the guestbook is filled in
    "world_dataverse_name": "",      # the guestbook answers, sent with each download (kept on this PC only)
    "world_dataverse_email": "",
    "world_dataverse_institution": "",
    "world_dataverse_position": "",
    "world_dataverse_purpose": "Personal, non-commercial research",
    "world_dataverse_datasets": "",  # words or DOIs picking datasets (comma-separated); blank = every dataset with a data file
    "flags_on": True,                # small flags beside country names (in pickers, headings, tables and cards)
    # Looking after the sources (To do page, inbox, backups, scheduled refresh)
    "inbox_downloads": True,         # also file recent downloads from your Downloads folder whose source is certain (copied, never moved)
    "inbox_downloads_days": 14,      # how far back in Downloads to look
    "inbox_downloads_folder": "",    # blank: your own Downloads folder
    "sources_off": "",               # sources switched off on Data status: never fetched, never on the To do list
    "refresh_alongside": True,       # slow, polite sites (Metaculus, Polymarket, Global Firepower, NSIDC, IODA, Overpass...) fetched in lanes of their own during a refresh, one request at a time per site
    "build_reuse": True,             # skip a rebuild when nothing new came in; reuse build steps whose inputs are unchanged
    "warm_after_build": True,        # the slowest pages worked out once a minute after each new build
    "marketmonitor_file": True,      # var/out/marketmonitor.json written after each new build and once a day, for other apps
    "prebuilt_keep": True,           # slow answers that only change with a build kept on disk (var/prebuilt), read back after a restart
    "prebuilt_stale": True,          # while a new build's copy is made, show the last one with a note saying it is the past copy
    "schedule_on": True,             # Windows runs refresh.bat on its own (update.bat makes the task)
    "schedule_often": "daily",
    "schedule_day": "sun",
    "schedule_time": "03:00",
    "schedule_wake": False,          # Windows wakes a sleeping PC for the scheduled refresh; off: a missed night runs when the PC is next on
    "timetables_on": True,           # the task wakes every hour and fetches only what each timetable says is due (Settings > Timetables)
    "timetables_hidden": True,       # the hourly run opens no window (conhost --headless, Windows 10 1809 or later)
    "refresh_note": True,            # the Briefing shows a note on the last scheduled refresh until closed
    "selfcheck_weekly": True,        # the app checks itself once a week after a new build and keeps the results (Self check > Past checks)
    "backup_on_update": True,        # update.bat backs up your saved files, settings and keys first (once a day at most)
    "backup_folder": "",             # blank: worldmodel-backups beside the worldmodel folder
    "backup_keep": 10,               # full backups kept (each with the nightly changes after it); older ones the app made are removed
    "backup_nightly": True,          # the scheduled refresh also backs up the files that changed since the last backup
    "backup_full_days": 7,           # a full backup at least this often; backups in between hold only the files that changed
    "address_check_days": 7,         # a refresh checks that the download addresses still answer this often (0: never)
    "quiet_check": True,             # after each build, look for figures that stopped being updated while the download still works
    "layout_check": True,            # compare each new download's files, columns and units with the last one
    "layout_hold": True,             # keep the old data when a new download's units moved or a missing column emptied a figure
    "backup_keys": False,            # put .env (keys and passwords, in plain text) in backups; off: only the key names
    "backup_big_mb": 200,            # files bigger than this (big downloads the site can give again) are left out; 0 keeps all
    "nas_backup_folder": "",         # a second copy on a network drive, such as \\server\Backups (a worldmodel folder is made in it); blank: NAS_BACKUP_FOLDER in .env, else off
    "nas_backup_days": 7,            # the scheduled refresh copies to the NAS once this many days have passed since the last copy that worked
    "nas_backup_full_days": 28,      # a full NAS copy at least this often; the weekly ones between hold only what changed
    "nas_backup_keep": 3,            # full NAS copies kept, each with the weekly ones after it; older ones the app made are removed
    "nas_backup_gathered": True,     # the NAS copy also holds what the app gathered and cannot fetch again (planes, ships, own forecasts, zones ...); off: the same files as the local backup
    "nas_backup_big_mb": 0,          # files bigger than this are left out of the NAS copy; 0 keeps all
    # The public API (/api/public/v1) for scripts, the Python client, Excel and AI assistants (Settings > API access)
    # Speed (Settings > How the web app runs > Speed; the Speed page in the Data menu)
    "speed_record": True,            # time every API call, page and map layer as you use the app; off: the Speed page shows sweeps only
    "speed_queries": True,           # count warehouse queries in each call (how many, how long, the same one again); off: "why slow" guesses less
    "speed_slow_api_s": 1,           # an API call slower than this is listed as slow
    "speed_slow_page_s": 5,          # a page slower than this (opening to its last data drawn) is listed as slow
    "speed_slow_layer_s": 5,         # a map layer slower than this (ticked to drawn) is listed as slow
    "speed_keep_days": 30,           # days of timings kept in var/reports/speed (sweeps are kept 20 deep)
    "build_memory_gb": 24,           # most memory (GB) the database may hold while a rebuild runs; past it, it works from disk (slower); 0 = no limit of ours (DuckDB's own, 80% of the PC)
    "memory_record": True,           # note the memory each refresh and build uses, per stage (var/reports/memory); off: Data status > Refreshes shows no memory and gives no note when a run uses far more than usual
    "db_threads": 4,                 # CPU threads the API's warehouse reads may use at once; 0 = every core (DuckDB's own default)
    "api_readers": 3,                # extra copies of the API that only answer calls that read, behind the same address; 0 = one process as before (next start.bat)
    "api_same_page": True,           # a page's calls keep to one of them (it then has their pieces in memory), unless it is clearly busier
    "background_process": True,      # heavy background work (forecast scores, worked-out timetables, NZ land use) in a helper program beside the API
    "background_wait_idle": True,    # background work (watches, scores, sweeps) waits until nobody has used the app for background_idle_minutes
    "background_idle_minutes": 2,    # how long without a click, key or scroll in the app counts as idle
    "quiet_hours_on": True,          # the biggest rounds (field, region, zone and project watches, worked-out timetables) run in quiet hours
    "quiet_hours_from": 1,           # quiet hours start (hour of the day, this PC's clock)
    "quiet_hours_to": 6,             # ... and end
    "web_dev_mode": False,           # off: start.bat serves a built (faster) web app, built by update.bat; on: the development server
    "find_data": True,               # Find data page: search Dateno's index of open datasets (needs DATENO_API_KEY); off hides the page and its links
    "data_console": False,           # off: no Data console page; on: read-only questions in SQL to the warehouse, from this PC only
    "query_ai": True,                # Query page: let the local AI place words its rules don't know (off: such words are only flagged)
    "api_public_on": False,          # off: nothing outside the app itself can read the data through the public API
    "api_daily_limit": 2000,         # calls a day for each key (calls from this PC need no key and are not limited)
    # The weekly digest (Briefing > Week)
    "digest_on": True,               # make each week's digest on the first visit after Monday, and keep it
}
CHOICES = {"weather_grid_measure": ("rain", "temp", "snow", "sun", "soil", "wind", "humid", "drought"), "weather_grid_show": ("normal", "value"), "projects_every": ("monthly", "weekly"), "shipyards_every": ("monthly", "fortnightly"), "profile_tab": ("overview", "everything"), "profile_chart_size": ("small", "full"), "timeline_view": ("strip", "list"), "money_unit": ("usd", "nzd", "ppp"), "stress_parts": ("all", "original"), "pressures_in_forecast": ("better", "all", "none"), "text_size": ("normal", "large", "larger"), "page_width": ("narrow", "wide", "whole"), "click_mode": ("popup", "select"), "history_here_tab": ("overview", "rulers", "weapons", "forts", "visit", "land", "faith", "people", "events", "more"), "ships_area": ("pacific", "world"), "openwaters_areas": ("gaps", "view"), "weather_detail": ("1p00", "0p50", "0p25"),
           "weather_point": ("open_meteo", "met_norway"),
           "weather_model": ("gfs", "ecmwf"), "weather_warnings_min": ("moderate", "severe", "extreme"),
           "advisories_map_by": ("nz", "au", "gb", "us", "strictest"), "party_office": ("government", "state"),
           "forecast_ranges": ("80+95", "80", "none"), "ai_search_engine": ("brave", "searxng", "off"),
           "base_map": ("online", "local", "plain"), "bigevents_pager": ("green", "yellow", "orange", "red"), "bigevents_gdacs": ("orange", "red"),
           "map_key": ("card", "below"),
           "map_style_default": ("light", "deep", "signal"), "map_city3d_colour": ("orange", "blue", "green", "pink", "purple"),
           "map_ties_kind": ("fighting", "allies", "rivals", "buys", "sells", "bases", "missiles"),
           "map_look": ("plain", "relief", "satellite", "sharp", "night", "landcover"), "sharp_outside_nz": ("esri", "eox"), "relief_style": ("classic", "grey", "satellite"),
           "night_year": ("2016", "2012", "latest"), "land_cover_year": ("2021", "2020"), "land_cover_years_keep": ("every5", "every", "none"), "spot_change_source": ("lc10", "lcyears"), "spot_water_show": ("changes", "all"), "sea_floor_style": ("colour", "grey"), "lidar_map_year": ("newest",) + tuple(str(y) for y in range(2027, 2004, -1)), "roads_world": ("major", "all"),
           "map_worldview": ("default", "arg", "bdg", "bra", "chn", "deu", "egy", "esp", "fra", "gbr", "grc", "idn", "ind", "iso", "isr", "ita", "jpn",
                             "kor", "mar", "nep", "nld", "pak", "pol", "prt", "pse", "rus", "sau", "swe", "tur", "twn", "ukr", "usa", "vnm"), "spot_background": ("map", "satellite"), "map_tiles": ("local_first", "online"), "map_centre": ("pacific", "atlantic"),
           "relations_indicators": ("on", "all"), "storage_chart": ("clock", "lines"), "quality_show": ("A", "B", "C", "all", "starred"),
           "quality_type": ("", "level", "per_person", "rate", "index", "money", "count", "projection"),
           "start_page": ("briefing_after_refresh", "briefing", "map", "board"), "records_scope": ("key", "all"), "map_hexagons": ("auto", "on", "off"), "map_window": ("7d", "30d", "90d", "1y"), "map_news_window": ("6h", "24h", "3d", "7d"),
           "map_remember": ("always", "visit", "off"), "todo_badge": ("new", "all", "off"), "sure_marks": ("disagree", "all", "off"), "map_spike_join": ("0", "1", "2"), "map_spike_scale": ("linear", "sqrt"),
           "schedule_often": ("weekly", "daily"), "schedule_day": ("mon", "tue", "wed", "thu", "fri", "sat", "sun"),
           "schedule_time": tuple(f"{h:02d}:{m}" for h in range(24) for m in ("00", "30"))}
# Free text settings (addresses and model names), kept to one line.
TEXTS = {"ollama_url", "ai_model", "ai_model_compare", "searxng_url", "news_reliefweb_app", "world_dataverse_name",
         "world_dataverse_email", "world_dataverse_institution", "world_dataverse_position", "world_dataverse_purpose",
         "world_dataverse_datasets", "inbox_downloads_folder", "backup_folder", "nas_backup_folder", "distance_key_cities", "spot_ask_model", "spot_scan_model",
         "newsdesk_url", "newsdesk_folder"}
URLS = {"ollama_url", "searxng_url", "newsdesk_url"}
IDS = {"profile_average", "start_board", "map_ties_entity"}
IDLISTS = {"briefing_blocks_hidden", "projects_first", "history_map_groups", "profile_charts", "profile_cards_hidden", "voting_compare", "inferred_countries", "sectors_hidden", "discover_key_countries", "sources_off", "map_ships_hidden", "map_planes_hidden", "map_cameras_hidden", "map_landuse_hidden", "map_newsdesk_hidden", "map_blocs"}  # comma-separated ids, order kept
PARTNERS = {"fx_partners"}  # entity id -> idlist, at most 300
MONTHS = {"map_month"}  # "YYYY-MM" or ""
LETTERS = {"map_open_layers"}  # map layer letters, each once
LAYERSETS = {"map_layer_sets"}  # name -> layer letters, at most 30
BOXES = {"sat_places"}  # name -> [west, south, east, north] in degrees, at most 20
PROJECT_KINDS = {"projects_kinds"}  # kind -> true | false, at most 40
PROJECT_RULES = {"projects_rules"}  # kind -> a size (0 or more), at most 40
FADES = {"map_layer_opacity"}  # layer key (up to 20 characters) -> 0-1, at most 100
PHRASES = {"news_watch_words"}  # comma-separated words or short phrases, lower case
HEXLAYERS = {"map_hex_layers"}  # layer id -> "auto" | "on" | "off", at most 300
HEXNUMBERS = {"map_hex_number"}  # layer id -> "count" | "size", at most 300
BETTER = {"discover_better"}  # indicator id -> "higher" | "lower" | "neither", at most 5,000
PROFILES = {"profile_saved"}  # name -> {"charts": idlist, "hidden": idlist}, at most 30
WIDTHS = {"page_widths"}  # page key -> "narrow" | "wide" | "whole", at most 300
FAVOURITES = {"favourites"}  # [{"name": up to 80 characters, "href": a path in the app, up to 500}], at most 60
RANGES = {"weather_grid_from": (1940, 2020), "projects_per_month": (0, 1000), "shipyards_osm_min_ha": (1, 10_000), "projects_review_checks": (1, 48), "projects_warn_gb": (0, 10_000), "disk_limit_gb": (1, 10_000), "storage_warn_pct": (10, 99), "storage_critical_pct": (11, 100), "drive_free_warn_gb": (0, 10_000), "expiry_warn_days": (0, 90), "ships_world_every_hours": (0, 168), "ships_keep_days": (1, 3650), "ships_quiet_days": (0, 60), "openwaters_every_minutes": (2, 120), "openwaters_history_per_day": (0, 1440), "openwaters_history_days": (1, 365), "schedules_keep_days": (7, 800), "services_keep_days": (90, 3650), "routes_keep_days": (14, 3650), "inferred_asks_day": (0, 2000), "planes_keep_days": (1, 3650), "flight_lookups_month": (0, 100_000), "trains_keep_days": (1, 3650), "weather_days": (1, 10), "pictures_limit_gb": (0.1, 1_000), "basemap_limit_gb": (0.1, 5_000),
          "basemap_world_zoom": (4, 15), "port_weather_ports": (0, 400), "basemap_region_zoom": (8, 15), "numbeo_daily": (0, 200),
          "wikipedia_countries_daily": (0, 500), "wikipedia_cities_daily": (0, 500), "wikipedia_empires_daily": (0, 500),
          "history_event_min_links": (5, 200), "historic_min_links": (1, 200), "map_history_year": (-3400, 2024),
          "history_map_window": (1, 500), "history_map_labels": (0, 50), "history_map_rulers_most": (1, 30),
          "history_retention_days": (0, 36_500), "disaster_min_deaths": (0, 1_000_000),
          "transport_min_deaths": (0, 100_000), "relief_shading": (0, 1), "map_colours_over": (0, 1),
          "map_3d_exaggeration": (1, 5), "map_spike_height": (30, 400), "map_spike_width": (2, 24), "spot_change_from": (1992, 2025), "spot_change_to": (1993, 2025), "spot_min_sure": (0, 1), "sharp_save_maxzoom": (10, 20), "watch_dark_hours": (2, 168), "watch_dark_port_km": (1, 500), "watch_fields_max": (1, 200), "zones_full_km": (5, 300), "bigevents_quake_min": (4, 9), "bigevents_quake_near_min": (3, 9), "bigevents_near_km": (100, 5000), "bigevents_geonet_min": (3, 9), "bigevents_backfill_days": (0, 60), "bigevents_keep_days": (3, 365), "watch_fields_days": (1, 60), "worth_a_look_count": (0, 20), "cam_trial_cameras": (1, 20), "cam_trial_hours": (1, 168), "cam_trial_every_min": (5, 120), "road_speeds_every_min": (5, 120), "road_speeds_checks": (0, 16), "cam_counts_every_min": (10, 120), "cam_counts_checks": (0, 14), "region_samples": (8, 40), "region_check_days": (5, 30), "region_weather_budget": (500, 9000),
          "ranks_top_n": (0, 300), "crisiswatch_backfill": (0, 300), "scrape_gap_seconds": (2, 120), "forecast_horizon": (1, 50), "forecast_backtest_years": (1, 8), "forecast_yearly_max": (8, 3000), "trouble_min_change": (1, 20), "pressures_from": (1989, 2020),
          "relations_min_countries": (5, 200), "relations_min_years": (5, 60), "relations_max_minutes": (1, 1440),
          "relations_fdr": (0.001, 0.25), "sectors_trade_from": (1995, 2030), "climate_storms_from": (1980, 2030), "map_hospital_beds": (0, 10_000), "map_city3d_least": (0, 50_000_000), "map_quake_min": (0, 10), "map_newsdesk_min": (0, 100), "hospitals_overture_confidence": (0, 1), "internet_speeds_from": (2019, 2030), "internet_speeds_per_refresh": (1, 60),
          "acled_from_year": (1997, 2030), "ioda_from_year": (2020, 2030), "gfp_pages_per_refresh": (0, 145), "ai_temperature": (0, 2),
          "ai_context_tokens": (1024, 1_048_576), "ai_forecast_runs": (1, 7), "ai_forecast_rounds": (1, 6),
          "ai_forecast_brave_daily": (0, 1000), "ai_search_results": (1, 20), "brave_daily_limit": (0, 1_000_000),
          "brave_monthly_limit": (0, 10_000_000), "brave_free_monthly": (0, 10_000_000), "brave_price_per_1000": (0, 1_000),
          "storage_years": (2, 15), "discover_keep": (50, 5000), "discover_key_boost": (1, 5), "news_keep_days": (7, 36_500),
          "news_every_hours": (1, 720),
          "briefing_days": (1, 90), "briefing_lines": (3, 8), "screen_seconds": (5, 600), "air_change_hours": (0, 12), "map_hex_from": (100, 100000), "map_hex_px": (10, 80), "news_watch_outlets": (1, 5), "crowd_move_points": (1, 50), "crowd_score_days": (0, 365),
          "inbox_downloads_days": (1, 365), "backup_keep": (1, 100), "backup_full_days": (1, 90), "address_check_days": (0, 90), "backup_big_mb": (0, 100_000),
          "nas_backup_days": (1, 90), "nas_backup_full_days": (7, 365), "nas_backup_keep": (1, 52), "nas_backup_big_mb": (0, 100_000),
          "api_daily_limit": (10, 1_000_000), "cds_wait_minutes": (0, 120), "background_idle_minutes": (0, 60), "quiet_hours_from": (0, 23), "quiet_hours_to": (0, 23),
          "speed_slow_api_s": (0.1, 600), "speed_slow_page_s": (0.5, 600), "speed_slow_layer_s": (0.5, 600), "speed_keep_days": (1, 365), "db_threads": (0, 256), "build_memory_gb": (0, 1024), "api_readers": (0, 6), "api_readers_paused": (0, 6)}
WARN_AT, CRITICAL_AT = 0.80, 0.95

# Disk categories, in display order. "pictures" is media/ and has its own limit.
CATEGORIES = [("raw", "Raw downloads"), ("vintages", "Vintages (Parquet)"), ("builds", "Warehouse builds"),
              ("reports", "Reports and logs"), ("pictures", "Pictures and pages"), ("basemap", "Map files"), ("user", "Your files"),
              ("other", "Other")]


def home() -> Path:
    if os.environ.get("WORLDMODEL_HOME"):
        return Path(os.environ["WORLDMODEL_HOME"]).expanduser()
    wh = os.environ.get("WORLDMODEL_WAREHOUSE", "")
    if wh and Path(wh).expanduser().is_dir():
        return Path(wh).expanduser()
    return Path.cwd() / "var"


def user_dir() -> Path:
    """WORLDMODEL_USER_DIR, else WORLDMODEL_HOME/user, else ./var/user (where layouts have always been)."""
    if os.environ.get("WORLDMODEL_USER_DIR"):
        return Path(os.environ["WORLDMODEL_USER_DIR"]).expanduser()
    h = os.environ.get("WORLDMODEL_HOME")
    return (Path(h).expanduser() if h else Path.cwd() / "var") / "user"


def refresh_log_path(root: Path | None = None) -> Path:
    return (root or home()) / "warehouse" / "refresh_log.jsonl"


def scrape_log_path(root: Path | None = None) -> Path:
    return (root or home()) / "warehouse" / "scrape_log.json"


def read_scrape_log(root: Path | None = None) -> dict[str, dict]:
    """The last run of each source that reads web pages: source_id -> {at, planned, read,
    stopped (why it stopped early, or None), url, gap_seconds}. Written by worldmodel_data.scrape."""
    try:
        data = json.loads(scrape_log_path(root).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


# ----------------------------------------------------------------------------- settings
def _idlist(v) -> str:
    """Comma-separated ids, each checked, repeats dropped, order kept."""
    ids = [w.strip() for w in str(v or "").split(",")]
    return ",".join(dict.fromkeys(w for w in ids if re.fullmatch(r"[A-Za-z0-9_.:-]{1,80}", w)))[:8000]


LAYER_MARKS = "_*-!$();@:^=[]{}|+,<>'`/&#%?§"  # layer "letters" past the 62 letters and digits (never "." or "~")


def _letters(v) -> str:
    """Map layer letters, each once, in the order given."""
    return "".join(dict.fromkeys(c for c in str(v or "") if "a" <= c <= "z" or "A" <= c <= "Z" or "0" <= c <= "9"
                                 or c in LAYER_MARKS))[:80]


def _box(v) -> list[float] | None:
    """[west, south, east, north] in degrees, west below east and south below north, else None."""
    try:
        w, so, e, n = (float(x) for x in v)
    except (TypeError, ValueError):
        return None
    if not (-180 <= w < e <= 180 and -90 <= so < n <= 90):
        return None
    return [round(w, 4), round(so, 4), round(e, 4), round(n, 4)]


def clean_settings(data: dict, base: dict | None = None) -> dict:
    """The known settings from data, each checked and held to its range; the rest
    (and anything invalid) come from base, else the defaults."""
    out = dict(base or SETTINGS)
    for key, default in SETTINGS.items():
        if key not in data:
            continue
        v = data[key]
        if isinstance(default, bool):
            out[key] = bool(v)
        elif key in FAVOURITES:
            if isinstance(v, str):
                try:
                    v = json.loads(v or "[]")
                except ValueError:
                    continue
            if not isinstance(v, list):
                continue
            out[key] = [{"name": " ".join(str(f.get("name") or f["href"]).split())[:80], "href": str(f["href"])[:500]}
                        for f in v[:60] if isinstance(f, dict) and isinstance(f.get("href"), str)
                        and f["href"].startswith("/") and not f["href"].startswith("//") and "\n" not in f["href"]]
        elif key in PROFILES:
            if isinstance(v, str):
                try:
                    v = json.loads(v or "{}")
                except ValueError:
                    continue
            if not isinstance(v, dict):
                continue
            out[key] = {" ".join(str(name).split())[:40]: {f: _idlist(p.get(f)) for f in ("charts", "hidden")}
                        for name, p in list(v.items())[:30] if str(name).strip() and isinstance(p, dict)}
        elif key in PARTNERS:
            if isinstance(v, str):
                try:
                    v = json.loads(v or "{}")
                except ValueError:
                    continue
            if not isinstance(v, dict):
                continue
            out[key] = {str(k)[:40]: _idlist(x) for k, x in list(v.items())[:300]
                        if re.fullmatch(r"[A-Za-z0-9_-]{1,40}", str(k)) and _idlist(x)}
        elif key in HEXLAYERS:
            if isinstance(v, str):
                try:
                    v = json.loads(v or "{}")
                except ValueError:
                    continue
            if not isinstance(v, dict):
                continue
            out[key] = {str(k)[:40]: x for k, x in list(v.items())[:300]
                        if re.fullmatch(r"[A-Za-z0-9_-]{1,40}", str(k)) and x in ("auto", "on", "off")}
        elif key in WIDTHS:
            if isinstance(v, str):
                try:
                    v = json.loads(v or "{}")
                except ValueError:
                    continue
            if not isinstance(v, dict):
                continue
            out[key] = {str(k): x for k, x in list(v.items())[:300]
                        if re.fullmatch(r"[a-z0-9-]{1,40}", str(k)) and x in ("narrow", "wide", "whole")}
        elif key in HEXNUMBERS:
            if isinstance(v, str):
                try:
                    v = json.loads(v or "{}")
                except ValueError:
                    continue
            if not isinstance(v, dict):
                continue
            out[key] = {str(k)[:40]: x for k, x in list(v.items())[:300]
                        if re.fullmatch(r"[A-Za-z0-9_-]{1,40}", str(k)) and x in ("count", "size")}
        elif key in BETTER:
            if isinstance(v, str):
                try:
                    v = json.loads(v or "{}")
                except ValueError:
                    continue
            if not isinstance(v, dict):
                continue
            out[key] = {str(k)[:80]: x for k, x in list(v.items())[:5000]
                        if re.fullmatch(r"[A-Za-z0-9_.:-]{1,80}", str(k)) and x in ("higher", "lower", "neither")}
        elif key in LAYERSETS:
            if isinstance(v, str):
                try:
                    v = json.loads(v or "{}")
                except ValueError:
                    continue
            if not isinstance(v, dict):
                continue
            out[key] = {" ".join(str(name).split())[:40]: _letters(x) for name, x in list(v.items())[:30]
                        if str(name).strip() and _letters(x)}
        elif key in BOXES:
            if isinstance(v, str):
                try:
                    v = json.loads(v or "{}")
                except ValueError:
                    continue
            if not isinstance(v, dict):
                continue
            out[key] = {n: b for n, b in ((" ".join(str(name).split())[:40], _box(x)) for name, x in list(v.items())[:20]) if n and b}
        elif key in PROJECT_KINDS or key in PROJECT_RULES:
            if isinstance(v, str):
                try:
                    v = json.loads(v or "{}")
                except ValueError:
                    continue
            if not isinstance(v, dict):
                continue
            got: dict = {}
            for k, x in list(v.items())[:40]:
                if not re.fullmatch(r"[a-z_]{1,20}", str(k)):
                    continue
                if key in PROJECT_KINDS:
                    got[str(k)] = bool(x)
                    continue
                try:
                    f = float(x)
                except (TypeError, ValueError):
                    continue
                if f == f and f >= 0:
                    got[str(k)] = round(min(f, 1e9), 4)
            out[key] = got
        elif key in FADES:
            if isinstance(v, str):
                try:
                    v = json.loads(v or "{}")
                except ValueError:
                    continue
            if not isinstance(v, dict):
                continue
            fades: dict[str, float] = {}
            for k, x in list(v.items())[:100]:
                k = str(k)
                if not 0 < len(k) <= 20 or k.strip() != k:
                    continue
                try:
                    f = float(x)
                except (TypeError, ValueError):
                    continue
                if f == f:  # not NaN
                    fades[k] = round(min(1.0, max(0.0, f)), 2)
            out[key] = fades
        elif key in LETTERS:
            out[key] = _letters(v)
        elif key in MONTHS:
            t = str(v or "").strip()
            if t == "" or re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", t):
                out[key] = t
        elif key in PHRASES:
            words = [" ".join(w.lower().split()) for w in str(v or "").split(",")]
            words = [w for w in words if re.fullmatch(r"[a-z][a-z' -]{0,39}", w)]
            out[key] = ",".join(dict.fromkeys(words))[:1500]
        elif key in CHOICES:
            if v in CHOICES[key]:
                out[key] = v
        elif key in IDLISTS:
            out[key] = _idlist(v)
        elif key in IDS:  # one entity id such as g20 or NZL, or "" for none
            t = str(v or "").strip()
            if re.fullmatch(r"[A-Za-z0-9_]{0,40}", t):
                out[key] = t
        elif key in TEXTS:
            t = " ".join(str(v or "").split())[:200]
            if key in URLS:
                t = t.rstrip("/")
                if not re.fullmatch(r"https?://[^\s/$.?#][^\s]*", t):
                    continue
            out[key] = t
        elif isinstance(default, str):  # a comma-separated list of words
            out[key] = ",".join(w for w in (x.strip().lower() for x in str(v).split(",")) if re.fullmatch(r"[a-z_]{1,30}", w))[:400]
        elif isinstance(default, (int, float)):
            try:
                num = float(v)
            except (TypeError, ValueError):
                continue
            lo, hi = RANGES[key]
            num = min(hi, max(lo, num))
            out[key] = int(num) if isinstance(default, int) else round(num, 4)
    return out


_SETTINGS_READ: dict[str, tuple[bytes, dict]] = {}  # path -> (file bytes, cleaned settings)


def _settings_copy(d: dict) -> dict:
    return {k: (copy.deepcopy(v) if isinstance(v, (dict, list)) else v) for k, v in d.items()}


def load_settings(root: Path | None = None) -> dict:
    """Settings from the user folder (or root/user when given and no WORLDMODEL_USER_DIR). Checked once,
    then kept until the file's bytes change: the API asks on almost every call. The small file is read
    each time and compared, because on Windows a quick rewrite of the same size can keep the same time stamp."""
    base = root / "user" if root and not os.environ.get("WORLDMODEL_USER_DIR") else user_dir()
    path = base / "settings.json"
    try:
        raw = path.read_bytes()
    except OSError:
        return dict(SETTINGS)
    got = _SETTINGS_READ.get(str(path))
    if got and got[0] == raw:
        return _settings_copy(got[1])
    try:
        cleaned = clean_settings(json.loads(raw.decode("utf-8")))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return dict(SETTINGS)
    _SETTINGS_READ[str(path)] = (raw, cleaned)
    return _settings_copy(cleaned)


# One-off changes to saved settings, made once by `worldmodel-data upgrade` (update.bat).
# Each changes a value only while it still holds the old default, so a value the user picked stays.
SETTING_MOVES = [
    ("disk_limit_200", "disk_limit_gb", 100.0, 200.0),  # storage budget raised from 100 to 200 GB
    ("nightly_refresh_on", "schedule_on", False, True),  # the refresh runs by itself every night (update.bat makes the task)
    ("nightly_refresh_daily", "schedule_often", "weekly", "daily"),
    ("speed_slow_api_1", "speed_slow_api_s", 2, 1),  # API calls listed as slow from 1 s (was 2 s)
]


def apply_setting_moves(root: Path | None = None) -> list[str]:
    """Make the SETTING_MOVES not made yet to the saved settings. Returns the keys changed."""
    base = root / "user" if root and not os.environ.get("WORLDMODEL_USER_DIR") else user_dir()
    path, done_path = base / "settings.json", base / "setting_moves.json"
    try:
        done = set(json.loads(done_path.read_text(encoding="utf-8")))
    except (FileNotFoundError, ValueError, TypeError):
        done = set()
    todo = [m for m in SETTING_MOVES if m[0] not in done]
    if not todo:
        return []
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        saved = None  # nothing saved: the new defaults apply already
    except ValueError:
        return []  # unreadable: leave it alone
    changed = []
    if isinstance(saved, dict):
        for _name, key, old, new in todo:
            if saved.get(key) == old:
                saved[key] = new
                changed.append(key)
        if changed:
            path.write_text(json.dumps(saved, indent=2), encoding="utf-8")
    base.mkdir(parents=True, exist_ok=True)
    done_path.write_text(json.dumps(sorted(done | {m[0] for m in todo})), encoding="utf-8")
    return changed


# ----------------------------------------------------------------------------- disk use
def _size(path: Path) -> int:
    """Bytes under a folder. os.scandir's entries carry their sizes on Windows, so this is much
    quicker than a stat() of every file (the data folder holds hundreds of thousands)."""
    try:
        if path.is_file():
            return path.stat().st_size
    except OSError:
        return 0
    total, stack = 0, [str(path)]
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            total += e.stat(follow_symlinks=False).st_size
                    except OSError:
                        pass
        except OSError:
            pass
    return total


_USAGE: dict[str, tuple[float, dict[str, int]]] = {}  # root -> (when, bytes per category)
_USAGE_LOCK = threading.Lock()  # one count at a time; calls arriving meanwhile wait and reuse it


def disk_usage(root: Path | None = None, max_age: float = 0) -> dict[str, int]:
    """Bytes per category, plus "total". max_age: seconds an earlier count in this process may be
    reused for (a refresh asks several times within a minute; each count reads the whole folder)."""
    root = root or home()
    import time

    got = _USAGE.get(str(root))
    if max_age and got and time.monotonic() - got[0] <= max_age:
        return dict(got[1])
    asked = time.monotonic()
    with _USAGE_LOCK:
        got = _USAGE.get(str(root))
        if got and got[0] >= asked:  # counted by another call while this one waited
            return dict(got[1])
        return _disk_usage(root)


def _disk_usage(root: Path) -> dict[str, int]:
    import time

    out = {k: 0 for k, _ in CATEGORIES}
    if not root.exists():
        return {**out, "total": 0}
    for child in root.iterdir():
        name = child.name
        if name == "warehouse":
            for sub in child.iterdir():
                out["builds" if sub.name == "builds" else "reports"] += _size(sub)
        elif name == "media":
            out["pictures"] += _size(child)
        elif name in out:
            out[name] += _size(child)
        else:
            out["other"] += _size(child)
    out["total"] = sum(out.values())
    _USAGE[str(root)] = (time.monotonic(), dict(out))
    return out


def level(used: float, limit: float, warn_at: float = WARN_AT, critical_at: float = CRITICAL_AT) -> str:
    share = used / limit if limit else 0
    return "full" if share >= 1 else "critical" if share >= critical_at else "warn" if share >= warn_at else "ok"


def thresholds(s: dict | None = None) -> tuple[float, float]:
    """The warning and stronger-warning shares of a storage limit, from Settings (critical kept above warn)."""
    s = s or load_settings()
    warn = float(s.get("storage_warn_pct", 80)) / 100
    critical = max(warn + 0.01, float(s.get("storage_critical_pct", 95)) / 100)
    return warn, min(critical, 1.0)


def drive(root: Path | None = None, s: dict | None = None) -> dict | None:
    """Space on the drive that holds the data folder, with a level from Settings > drive_free_warn_gb:
    warn below it, critical below a quarter of it, full below 1 GB. None if the drive can't be read."""
    s = s or load_settings(root)
    root = root or home()
    probe = root
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    try:
        du = shutil.disk_usage(probe)
    except OSError:
        return None
    want = float(s.get("drive_free_warn_gb", 20)) * GB
    lvl = ("ok" if not want else "full" if du.free < GB else "critical" if du.free < want / 4
           else "warn" if du.free < want else "ok")
    return {"key": "drive", "label": "Drive the data is on", "used": du.used, "limit": du.total, "free": du.free,
            "free_warn": want, "level": lvl}


def storage(root: Path | None = None, freeable: bool = True, max_age: float = 0) -> dict:
    """Disk use against the limits in settings, with a warning level for each limit.
    freeable=False leaves out the old downloads that could go (a second walk of raw/)."""
    s = load_settings(root)
    root = root or home()
    use = disk_usage(root, max_age)
    warn, critical = thresholds(s)
    disk, pics = s["disk_limit_gb"] * GB, s["pictures_limit_gb"] * GB
    limits = [
        {"key": "disk", "label": "Whole data folder", "used": use["total"], "limit": disk, "level": level(use["total"], disk, warn, critical)},
        {"key": "pictures", "label": "Pictures and pages", "used": use["pictures"], "limit": pics,
         "level": level(use["pictures"], pics, warn, critical)},
        {"key": "basemap", "label": "Map files", "used": use["basemap"], "limit": s["basemap_limit_gb"] * GB,
         "level": level(use["basemap"], s["basemap_limit_gb"] * GB, warn, critical)},
    ]
    d = drive(root, s)
    if d:  # last, so limits[0] stays the whole data folder (a refresh reads it to skip big downloads)
        limits.append(d)
    order = ["ok", "warn", "critical", "full"]
    worst = max((lim["level"] for lim in limits), key=order.index)
    return {"home": str(root), "categories": [{"key": k, "label": label, "bytes": use[k]} for k, label in CATEGORIES],
            "total": use["total"], "limits": limits, "level": worst, "warn_at": warn, "critical_at": critical,
            "freeable": sum(f["bytes"] for f in freeable_raw(root)) if freeable else None}


def pictures_room(root: Path | None = None) -> int:
    """Bytes media/ may still grow by before the pictures limit in Settings."""
    limit = load_settings(root)["pictures_limit_gb"] * GB
    media = (root or home()) / "media"
    return int(limit - (_size(media) if media.exists() else 0))


# ----------------------------------------------------------------------------- freeing space
STAMP = re.compile(r"^\d{8}T\d{6}Z$")


def _live_raw(root: Path, source_id: str) -> str | None:
    """The raw folder of the newest vintage a build reads, when a held-back one is newer; else None."""
    found = []
    for m in (root / "vintages" / source_id).glob("*/manifest.json"):
        try:
            found.append(json.loads(m.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    good = [d for d in found if not d.get("held")]
    if len(good) == len(found) or not good:
        return None
    return str(max(good, key=lambda d: d.get("retrieved_at") or "").get("raw_dir") or "").replace("\\", "/") or None


def freeable_raw(root: Path | None = None, keep: int = 2) -> list[dict]:
    """Old raw downloads that can go: per source, all but the newest `keep` fetches,
    never one the download cache still points at. Vintages (the normalised data
    every build reads) are never offered."""
    root = root or home()
    raw = root / "raw"
    if not raw.exists():
        return []
    out = []
    for source in sorted(p for p in raw.iterdir() if p.is_dir()):
        try:
            cached = {Path(e["file"]).parent.as_posix() for e in
                      json.loads((source / "http_cache.json").read_text(encoding="utf-8")).values() if e.get("file")}
        except (FileNotFoundError, json.JSONDecodeError, AttributeError):
            cached = set()
        fetches = sorted((d for d in source.glob("*/*") if d.is_dir() and STAMP.match(d.name)
                          and d.parent.name != "_incoming"), key=lambda d: d.name)
        live = _live_raw(root, source.name)  # downloads held back (source_changes.py) may be newer than it
        for d in fetches[:-keep] if keep else fetches:
            rel = d.relative_to(root).as_posix()
            if rel in cached or rel == live:
                continue
            out.append({"source_id": source.name, "path": rel, "fetched": d.name, "bytes": _size(d)})
    return out


def free_raw(root: Path | None = None, keep: int = 2) -> dict:
    """Delete the old raw downloads listed by freeable_raw. Only ever on request."""
    root = root or home()
    removed, freed = [], 0
    for f in freeable_raw(root, keep):
        shutil.rmtree(root / f["path"], ignore_errors=True)
        if not (root / f["path"]).exists():
            removed.append(f["path"])
            freed += f["bytes"]
            try:  # drop the release folder too once it is empty
                (root / f["path"]).parent.rmdir()
            except OSError:
                pass
    return {"removed": removed, "freed_bytes": freed}


# ----------------------------------------------------------------------------- refresh log
def read_refresh_log(root: Path | None = None) -> list[dict]:
    """One record per refresh or build, oldest first. Builds from before the log
    existed are filled in from their reports and the stored vintages."""
    root = root or home()
    logged = [dict(r) for r in _logged_runs(refresh_log_path(root))]
    known = {r.get("build_id") for r in logged}
    backfill = [r for r in _from_reports(root, known) if r["build_id"] not in known]
    return sorted(logged + backfill, key=lambda r: r.get("started_at") or "")


_LOGGED: dict[str, tuple[tuple, list[dict]]] = {}  # log path -> (its size and time, its records)


def _logged_runs(p: Path) -> list[dict]:
    """The log's records, read again only when the file changed (it grows to megabytes; To do, Upkeep and the
    morning note each read it)."""
    try:
        st = p.stat()
    except OSError:
        return []
    stamp = (st.st_size, st.st_mtime_ns)
    hit = _LOGGED.get(str(p))
    if hit and hit[0] == stamp:
        return hit[1]
    out: list[dict] = []
    try:
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    except OSError:
        return []
    _LOGGED.clear()
    _LOGGED[str(p)] = (stamp, out)
    return out


_REPORTS: dict[str, tuple[tuple, list[dict]]] = {}  # root -> (the reports not in the log, their records)
_REPORTS_LOCK = threading.Lock()


def _from_reports(root: Path, known: set | frozenset = frozenset()) -> list[dict]:
    """Records for the builds whose reports are not in the refresh log (builds from before the log existed),
    worked out by one call at a time and kept until that set of reports changes. Only those reports and,
    when there are any, the vintage manifests are read: reading all of them (hundreds of reports, thousands
    of manifests) every few minutes made the Problems list take ten seconds on a big data folder."""
    reports = root / "warehouse" / "reports"
    try:
        names = sorted(p.stem for p in reports.glob("*.md"))
    except OSError:
        return []
    unknown = tuple(n for n in names if n not in known)
    with _REPORTS_LOCK:
        got = _REPORTS.get(str(root))
        if got and got[0] == unknown:
            return [dict(r) for r in got[1]]
        out = _read_reports(root, set(unknown)) if unknown else []
        _REPORTS[str(root)] = (unknown, out)
        return [dict(r) for r in out]


def _read_reports(root: Path, only: set[str] | None = None) -> list[dict]:
    """A record per build report (only: just the reports with these names; the rest are passed over unread)."""
    reports = root / "warehouse" / "reports"
    if not reports.exists():
        return []
    manifests = []
    for m in (root / "vintages").glob("*/*/manifest.json"):
        try:
            manifests.append(json.loads(m.read_text()))
        except (OSError, json.JSONDecodeError):
            pass
    out = []
    previous = ""
    for rep in sorted(reports.glob("*.md")):
        build_id = rep.stem
        try:
            started = datetime.strptime(build_id, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).isoformat()
            if only is not None and build_id not in only:
                previous = started
                continue
            text = rep.read_text(encoding="utf-8")
        except (ValueError, OSError):
            continue
        counts = {s: 0 for s in ("pass", "warn", "fail", "skip")}
        for line in text.splitlines():
            cells = [c.strip() for c in line.split("|")]
            if len(cells) >= 5 and cells[3] in counts:
                counts[cells[3]] += 1
        # Vintages fetched since the previous build were what this build brought in.
        new = [m for m in manifests if previous < m.get("retrieved_at", "") <= started]
        out.append({
            "build_id": build_id, "kind": "build", "started_at": started, "finished_at": None, "backfilled": True,
            "status": "failed" if "FAILED" in (text.split("\n", 3)[2:3] or [""])[0] else "ok", "checks": counts,
            "sources": [{"source_id": m["source_id"], "status": "new", "vintage": m["vintage"], "rows": m.get("row_count"),
                         "download_bytes": sum(f.get("bytes", 0) for f in m.get("files", []))} for m in new],
            "disk": None,
        })
        previous = started
    return out


# ----------------------------------------------------------------------------- problems
# What a failed check means, by check id prefix (first match wins): title, what happened.
CHECK_MEANINGS = (
    ("dbt:unique_combination", "Duplicate rows",
     "A source gave two values for the same country, indicator and year, so the build stopped rather than pick one."),
    ("dbt:within_indicator_bounds", "Values outside the plausible range",
     "Some values are far outside the range set for their indicator, usually a slip or a change of units in the source."),
    ("dbt:not_null", "Required values missing", "Some rows lack a value the warehouse needs, such as a country or indicator."),
    ("dbt:relationships", "Rows that point at nothing",
     "Some rows name a country, indicator or source that the catalogue does not know."),
    ("dbt:accepted_values", "Unexpected codes", "Some rows carry a code (frequency, status, variant, type) that is not allowed."),
    ("dbt:assert_age_groups", "Age groups do not add up", "Population by age does not add up to the total population."),
    ("dbt:assert_", "Totals do not add up", "Totals for the world, continents or groups do not match their parts."),
    ("dbt:", "A warehouse step failed", "One of the steps that builds the warehouse tables stopped with an error."),
    ("coverage:", "Too few countries", "An indicator covers far fewer countries than expected."),
    ("shrinkage", "A source lost many rows",
     "Compared with the last good build, a source lost more than three quarters of the rows for some indicators; "
     "often a download cut short or a file whose layout changed. Smaller drops only warn."),
    ("spot:", "Known value does not match", "A value checked against its published figure no longer matches."),
    ("whatif:", "Population model check failed", "The population what-if model no longer reproduces the UN figures."),
)
AFTER_FAILED_BUILD = ("Nothing changed in the app: it keeps the last good data. Copy the details and send them "
                      "in the project thread to get it fixed.")
AFTER_SHRINK = ("Nothing changed in the app: it keeps the last good data. A drop this large (over three quarters of "
                "the rows) usually means a download cut short, so the build stops on it. If the source really "
                "publishes this little now, accept the smaller source and the next build goes ahead; otherwise copy "
                "the details and send them in the project thread to get it fixed.")
WARNING_DAYS = 14
SHRANK_EXPLAIN = ("Compared with the build before, a source lost more than a tenth of the rows for some indicators. "
                  "The build went ahead with the smaller data: usually the source now publishes less.")
AFTER_SHRANK = ("Nothing is stopped. If the drop looks wrong (a download cut short), copy the details and send them "
                "in the project thread; the earlier figures can be fetched again.")
AFTER_FAILED_FETCH = ("The source kept its previous data and the rest of the refresh went ahead. If it keeps "
                      "happening, copy the details and send them in the project thread.")


def accepted_shrinks_path(root: Path | None = None) -> Path:
    return (root or home()) / "warehouse" / "accepted_shrinks.json"


def accepted_shrinks(root: Path | None = None) -> dict[str, dict]:
    """source -> {"vintage", "at"}: sources whose smaller download you accepted. Only that vintage
    is let through the shrinkage check; a later download that shrinks again stops the build again."""
    try:
        data = json.loads(accepted_shrinks_path(root).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def latest_vintage(source_id: str, root: Path | None = None) -> str | None:
    """The newest stored vintage of a source (what the next build reads)."""
    best = None
    for m in ((root or home()) / "vintages" / source_id).glob("*/manifest.json"):
        try:
            d = json.loads(m.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if d.get("vintage") and not d.get("held") and (best is None or (d.get("retrieved_at") or "") > (best.get("retrieved_at") or "")):
            best = d
    return best["vintage"] if best else None


def spare(path: Path) -> Path:
    """The temporary file to write before swap() puts it in place: a name of this writer's own, so two threads,
    or two of the app's processes, saving the same file at once don't trip over each other's half-written copy."""
    return path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")


def swap(tmp: Path, path: Path) -> None:
    """Put a finished temporary file in place. On Windows that fails for a moment while anyone reads or swaps the
    file, so it is tried again for about two seconds."""
    for i in range(10):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if i == 9:
                Path(tmp).unlink(missing_ok=True)
                raise
            time.sleep(0.05 * (i + 1))


def clear_spares(folder: Path | None = None, older_s: float = 86400) -> int:
    """Remove temporary files left in the user folder by an app stopped in the middle of a save."""
    n, folder = 0, folder or user_dir()
    for p in folder.rglob("*.tmp") if folder.is_dir() else ():
        try:
            if time.time() - p.stat().st_mtime > older_s:
                p.unlink()
                n += 1
        except OSError:
            continue
    return n


def save_bytes(path: Path, data: bytes) -> None:
    """Writes a file whole: a reader in this process or another never sees half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = spare(path)
    tmp.write_bytes(data)
    swap(tmp, path)


def save_json(path: Path, data, **dumps) -> None:
    """Write JSON whole or not at all (a temporary file, then swapped in): a reader never meets a half-written
    file, which the stores here would take as empty and the next save would keep."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = spare(path)
    tmp.write_text(json.dumps(data, **dumps), encoding="utf-8")
    swap(tmp, path)


def accept_shrink(source_id: str, root: Path | None = None) -> dict:
    """Let the newest vintage of a source through the shrinkage check (it publishes less now)."""
    vintage = latest_vintage(source_id, root)
    if not vintage:
        raise ValueError(f"no stored download of {source_id}")
    data = accepted_shrinks(root)
    data[source_id] = {"vintage": vintage, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    save_json(accepted_shrinks_path(root), data, indent=1)
    return data[source_id]


def _meaning(check_id: str) -> tuple[str, str]:
    for prefix, title, explain in CHECK_MEANINGS:
        if check_id.startswith(prefix):
            return title, explain
    return check_id, "A validation check failed."


def _report_failures(root: Path, build_id: str | None) -> list[dict]:
    """The failed checks of a build from its report, for runs logged before failures were recorded."""
    if not build_id:
        return []
    try:
        text = (root / "warehouse" / "reports" / f"{build_id}.md").read_text(encoding="utf-8")
    except OSError:
        return []
    out, by_id, current = [], {}, None
    for line in text.splitlines():
        cells = [c.strip() for c in line.split("|")]
        if len(cells) >= 6 and cells[3] == "fail":
            by_id[cells[1]] = {"check_id": cells[1], "kind": cells[2], "detail": cells[4], "examples": []}
            out.append(by_id[cells[1]])
        elif line.startswith("## "):
            m = re.match(r"## Failing rows: (.+)$", line)
            current = by_id.get(m.group(1).strip()) if m else None
        elif current is not None and line.startswith("- ") and len(current["examples"]) < 12:
            current["examples"].append(line[2:])
    return out


def problems(root: Path | None = None) -> list[dict]:
    """Each distinct failure in the refresh log (a failed check, a source that could not be
    downloaded, a build that stopped), with how often it happened, when first and last,
    and whether it is still open (no successful run since). Open ones first, newest first."""
    root = root or home()
    try:
        from worldmodel_contract import catalogue
        names = {s.id: s.name for s in catalogue.sources().values()}
    except Exception:  # noqa: BLE001 - names are a nicety
        names = {}
    runs = read_refresh_log(root)
    found: dict[str, dict] = {}

    def note(key: str, when: str, run: dict, **info) -> None:
        p = found.setdefault(key, {"key": key, "times": 0, "first_seen": when, "in_a_row": 0, "runs": [], **info})
        p.update({k: v for k, v in info.items() if v not in (None, "", [])})
        p["times"] += 1
        p["last_seen"] = when
        p["build_id"] = run.get("build_id")
        p["runs"].append(when)

    builds: list[tuple[str, set[str] | None]] = []  # (when, failing check keys); None when not known
    fetches: dict[str, list[tuple[str, bool]]] = {}  # source -> (when, fetched ok)
    for run in runs:
        when = run.get("started_at") or ""
        for s in run.get("sources") or []:
            sid = s.get("source_id")
            if s.get("status") == "error":
                note(f"fetch:{sid}", when, run, kind="fetch", source_id=sid,
                     title=f"Download failed: {names.get(sid, sid)}",
                     explain="The source could not be fetched.", todo=AFTER_FAILED_FETCH,
                     summary=s.get("error") or "", examples=[])
            if s.get("status") in ("new", "unchanged", "error") or s.get("settled"):  # settled: skipped on purpose, nothing to fix
                fetches.setdefault(sid, []).append((when, s.get("status") != "error"))
            elif s.get("status") == "skipped" and s.get("fetched_at"):
                # not due yet, and its stored data was fetched at that time (by another run, or by
                # load.bat): a failure before then is fixed even though this run left the source alone
                fetches.setdefault(sid, []).append((s["fetched_at"], True))
        if run.get("kind") == "load":  # files loaded by hand: they clear a refused download, but are not a build
            continue
        if run.get("status") == "ok":
            builds.append((when, set()))
            shrunk_ok: dict[str, list[dict]] = {}
            for f in run.get("shrank") or []:
                parts = (f.get("check_id") or "").split(":")
                if len(parts) >= 3:
                    shrunk_ok.setdefault(parts[1], []).append(f)
            for sid, fs in shrunk_ok.items():
                if all("(expected:" in (f.get("detail") or "") for f in fs):
                    continue  # shrank on purpose (codes moved to another stage): nothing to look at
                # Went live with fewer rows: worth a look, but nothing is stopped.
                name = names.get(sid, sid)
                lines = [f"{f['check_id'].split(':', 2)[2]}: {f.get('detail') or ''}" for f in fs]
                summary = lines[0] if len(lines) == 1 else f"{len(lines)} indicators, e.g. {lines[0]}"
                note(f"shrank:{sid}", when, run, kind="warning", check_id=f"shrinkage:{sid}", source_id=sid,
                     source_name=name, title=f"{name} has fewer rows now", explain=SHRANK_EXPLAIN,
                     todo=AFTER_SHRANK, summary=f"{name} ({sid}): {summary}", examples=lines[:12])
            continue
        if run.get("status") != "failed":
            continue
        failures = run.get("failures")
        if failures is None:
            failures = _report_failures(root, run.get("build_id"))
        keys: set[str] | None = set()
        if not failures:
            error = run.get("error") or "the build stopped"
            key = "build:" + re.sub(r"\d+", "#", error.split(":")[0])[:80]
            note(key, when, run, kind="build", title="The build stopped", explain=error, todo=AFTER_FAILED_BUILD,
                 summary=error, examples=[])
            keys = None if "validation gate" in error else {key}  # gates failed but not recorded: unknown which
        shrunk: dict[str, list[dict]] = {}  # source -> its series that lost rows in this run
        for f in failures:
            cid = f.get("check_id", "?")
            parts = cid.split(":")
            if parts[0] == "shrinkage" and len(parts) >= 3:
                shrunk.setdefault(parts[1], []).append(f)
                continue
            title, explain = _meaning(cid)
            note(f"check:{cid}", when, run, kind="check", check_id=cid, title=title, explain=explain,
                 todo=AFTER_FAILED_BUILD, summary=f.get("detail") or "", examples=f.get("examples") or [])
            keys.add(f"check:{cid}")
        for sid, fs in shrunk.items():
            # One problem per source, naming it, however many of its indicators shrank.
            name = names.get(sid, sid)
            lines = [f"{f['check_id'].split(':', 2)[2]}: {f.get('detail') or ''}" for f in fs]
            summary = lines[0] if len(lines) == 1 else f"{len(lines)} indicators, e.g. {lines[0]}"
            note(f"check:shrinkage:{sid}", when, run, kind="check", check_id=f"shrinkage:{sid}", source_id=sid,
                 source_name=name, shrink=True, title=f"{name} lost many rows", explain=_meaning("shrinkage")[1],
                 todo=AFTER_SHRINK, summary=f"{name} ({sid}): {summary}", examples=lines[:12])
            keys.add(f"check:shrinkage:{sid}")
        builds.append((when, keys))

    recent = (datetime.now(timezone.utc) - timedelta(days=WARNING_DAYS)).isoformat()
    for p in found.values():
        if p["kind"] == "warning":  # nothing to fix: shown for a while (or until marked done on To do)
            p["fixed_at"], p["open"], p["in_a_row"] = None, p["last_seen"] >= recent, 1
            p.pop("runs")
            continue
        # Each later attempt either shows the problem again or shows it gone; a build stops
        # on every failing check at once, so one failing on something else still clears it.
        if p["kind"] == "fetch":
            attempts = [(w, not ok) for w, ok in fetches.get(p["source_id"], [])]
        else:
            attempts = [(w, p["key"] in k) for w, k in builds if k is not None]
        p["fixed_at"] = next((w for w, hit in attempts if w > p["last_seen"] and not hit), None)
        p["open"] = p["fixed_at"] is None
        n = 0
        for w, hit in reversed([a for a in attempts if a[0] <= p["last_seen"]]):  # failures in a row up to the latest
            if not hit:
                break
            n += 1
        p["in_a_row"] = n
        p.pop("runs")
    out = sorted(found.values(), key=lambda p: p["last_seen"], reverse=True)
    return sorted(out, key=lambda p: not p["open"])
