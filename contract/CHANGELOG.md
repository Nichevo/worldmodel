# Contract changelog

Changes to the warehouse schema, stream definitions and catalogue formats.
External tools that read the API or the warehouse should check this file.

## 1.26.0, seventh catalogue addition (2027-01-01, no schema change)

- New catalogue files: `campaigns.yaml` (twelve past wars told step by step: sides, the states on each, moves, battles, front
  lines; `catalogue.campaigns()`), `trade_routes.yaml` (13 old trade routes with the years each was in use;
  `catalogue.trade_routes()`) and `peoples.yaml` (which names in historical-basemaps are peoples and cultures, and what to
  call them; `catalogue.peoples()`).
- New sources `historical_basemaps` (geo layer `past_peoples`) and `itinere_roads` (geo layer `roman_roads`), both in `geo_features`.
- New settings `peoples_fetch`, `roman_roads_fetch`, `history_map_peoples` and `history_map_voyages` (all on).
- API: `/long/peoples`, `/long/peoples/shapes`, `/long/trade-routes`, `/long/campaigns` and `/long/campaigns/<id>/lands`.

## 1.26.0, sixth catalogue addition (2026-12-30, no schema change)

- New setting `cam_counts_skip_unclear` (on): the city view's camera counts leave out pictures spoiled by rain or mist.

## 1.26.0, fifth catalogue addition (2026-12-30, no schema change)

- New setting `build_memory_gb` (24): the most memory the database holds while a rebuild runs; 0 = no limit.
- Group totals (`aggregates`) are worked out in 16 parts. The figures are the same.

## 1.26.0, fourth catalogue addition (2026-12-24, no schema change)

- New catalogue file `bank_crises.yaml`: 164 banking crises in 120 countries, 1970 to 2025, from the appendix table of IMF
  Working Paper 2026/094 (`catalogue.bank_crises()`).
- API: `/crises` has `banks` (those crises by country and year). `/transport/watch` has `refreshing`: true when the answer is
  the last one while a newer one is worked out.
- API: `/sectors/<id>`, `/transport/pressure/causes` and `/transport/pressure/map` are kept per build, so after a rebuild the
  first answer can be the build before's, with the header `X-Past-Copy`.

## 1.26.0, third catalogue addition (2026-12-24, no schema change)

- New indicator `tourist_arrivals_un` (UN Tourism through Our World in Data, `owid_grapher` fetch_version 9): overnight
  visitors to 2024, where the World Bank's series stops earlier. Both are kept, each with its source.
- API: `/records?entity=<id>` gives one country's latest-year records. It marks nothing as seen.
- New settings: `briefing_blocks_hidden` and `briefing_lines` (which blocks the Briefing shows, and how many lines each),
  `profile_chart_size` (`small` or `full`: the charts in a country page's sections).

## 1.26.0, second catalogue addition (2026-12-24, no schema change)

- `sp_lithium_raw` counts lithium in both sources: World Mining Data's lithium oxide is multiplied by 0.4645 (`wmd_times`
  in `sectors.yaml`), so it is no longer under `differ` in `sureness.yaml`. The Sectors pages take iron ore and phosphate
  rock, which the two sources still count in different ways, from one source only; a stage has a `production_note`.
- "Congo, D.R.", "D.R. Congo" and "Lao P.D.R." are known names, so World Mining Data's DR Congo rows are read again.
- `m_reserves_usd` (World Bank GEM) is given in millions of US dollars at the source, and was read as dollars; a World Bank lending rate of 0 is a gap.
- Wildfires with a two-digit year belong to this century.
- `economy_now.yaml`: the change in jobs, the trade balance and inventories is given in the figure's own unit (`change: pt`).
- `discover.merge_alike`: the World line of a merged find comes from one source, not from all of them in turn.
- New setting `news_watch_headline` (on): a watched word counts in the news only when it is in the headline.
- API: `/watchlist` items carry a `title` in words for figures and forecasts too.

## 1.26.0, catalogue addition (2026-12-24, no schema change)

- `traffic_impacts` counts fewer hits (new module `porthits.py`): the app's own events are looked for only at the ports
  and straits their title or place names, and internet outages, cut cables, road and air accidents, heatwaves and
  outbreaks other than Covid-19 not at all; `hazard` is now one of `porthits.KINDS`; `entity_id` is the place's own
  country; `clear` also asks that the fall stands out from the place's usual ups and downs. The worst week is looked
  for up to one week after the event's end (it was four).
- Disasters whose EM-DAT end year is a typing slip (Hurricane Keith of 2000 "ending" in 2026) have no end date.
- New catalogue `source_subjects.yaml` (`catalogue.source_subjects()`): every source under one of 20 subjects, for the
  Source guide and Data status. A source added to the registry is added there too, or
  `test_every_source_has_a_subject` fails.
- Some World Bank shares carry the unit of their own name (high-technology exports are "% of manufactured exports",
  not "% of GDP"); the values are the same.
- WORLD Policy Analysis rules are named in words, not by their column codes.
- About 40 names and notes in the catalogues that were cut off at a comma are whole again
  (`test_no_text_in_the_lists_is_cut_at_a_comma`).
- `discover.for_country(find, entity)`: a find shared by several countries as one country's page should say it; members of
  a merged find carry their own `headline`. A merged record reads "23 countries had their highest house prices in years".
- `relations.built_from` also knows families of figures that are near-copies (`_KIN`).
- API: `GET /flows` has a kind `goods` (biggest goods partners, CEPII BACI). `GET /records` and `/whatsnew` leave out years,
  quarters and months that are not over, and name near-copies of a record under `also`. `GET /discover-entity/{id}` gives
  the country's own wording. New: `/disease/outbreak-list`, `/forecast-scores/league`, `/transport/pressure/span`.

## 1.26.0 (2026-12-22)

- New table `ohm_states`: OpenHistoricalMap's countries and empires, one row per boundary relation with exact
  start and end dates (as written and as decimal years), Wikidata id, Wikipedia article and the events that began
  and ended it (new source `ohm_states`). Absent before 1.26.0; readers should treat it as empty.
- New settings `ohm_states_fetch`, `history_ohm`, `history_ohm_inner`, `history_ohm_date`, `history_ohm_where` and
  `history_border_source`.

## 1.25.0 (2026-12-22)

- New table `weather_grids`: rain, temperature, snow, sunshine, soil moisture, wind and humidity for every half-degree square
  and month (ERA5 monthly means, new source `era5_monthly`), and the SPEI-3 drought index on the same squares
  (source era5_drought), with each month's 1991-2020 normal as year 0. Absent before 1.25.0; readers should
  treat it as empty.
- New contract module `weather_grid.py`: the measures, the grid's shape, `row_col` and `centre`.
- New settings `weather_grid_fetch`, `weather_grid_from`, `weather_grid_measure` and `weather_grid_show`.

## 1.24.0 (2026-12-08)

- Our estimates: new status `I` (schema.STATUS_OURS) for values the build works out itself where the
  first-ranked source has none. Rules and limits in the new module `estimates.py`.
- New table `estimates`: countries' missing yearly values filled between two sourced years (method
  `between`, at most 10 years apart) or from a second source's change (method `second_source`), with the
  years, values and source each came from.
- New view `series_filled`: `series` plus our estimates and group figures with members filled. Both views
  gain `members_estimated` and `how` (a sentence saying how an estimate was made; empty in `series`).
  `series` itself stays sourced values only.
- `aggregates` gains `members_estimated`, `value_sourced`, `status_sourced`, `coverage_sourced` and
  `members_sourced`: `value` now counts members' estimates too (their own, or their latest value carried up
  to 3 years), the `*_sourced` columns do not.
- Indicators with no aggregation rule get one for group figures when their unit says how: shares of GDP
  are averaged by GDP, per-person figures by people (`estimates.group_rule`).

## 1.23.0, catalogue addition (2026-12-08, no schema change)

- New catalogue `connections.yaml` (read by `catalogue.connections()`): the app's forecast models with
  the figures each reads and forecasts, the menu's pages with the data areas each shows, and the stories
  with the figures each draws. The API's `/connections`, `/connections/thing` and `/connections/search`
  put the web of links together from it and from the existing catalogues and relationship scan.

## 1.23.0 (2026-12-07)

- New table `source_agreement`: for every country, measure and year with two or more sources, how far
  apart the independent sources are and a mark (solid, some, disputed, differ, one). Absent before
  1.23.0; readers should treat it as empty.
- New catalogue `sureness.yaml` and module `sureness.py`: thresholds, sources that copy others, measures
  whose sources count different things, hand-kept disputes with reasons, and disputed kinds of number
  (expert scores, unreported crime, war deaths, modelled figures...) that apply even with one source.
- New setting `sure_marks` (off, disagree, all).

## 1.22.0 (2026-12-06)

- New table `land_grids`: land cover drawn onto squares, one byte a square in bands, for counting any
  area over the survey years. First grid `nz_lcdb`: New Zealand's Land Cover Database on 200 m squares in
  NZTM2000, one grid per survey year (source nz_lcdb). Absent before 1.22.0; readers should treat it as empty.
- New contract module `landuse.py`: the map's 15 land use kinds (`KINDS`), LCDB classes grouped to them
  (`LCDB_GROUPS`), the LCDB grid's shape and `lonlat_to_nztm`/`nztm_to_lonlat`, and the OpenStreetMap
  tags counted for drawing history (`OSM_HISTORY`).
- `land.lcdb_code` reads a class from its code or its name (LCDB v6 Name_<year> columns).

## 1.21.0 (2026-12-05)

- New table `farm_grids`: where crops are grown (MapSPAM 2020, 44 crops, hectares) and farm animals
  kept (FAO GLW 4 2020, six animals, head) in 5 arc-minute squares, one byte a square in bands of
  5 degrees, with the top crop and top animal of each square (new source farm_grid). Absent before
  1.21.0; readers should treat it as empty.
- `crops.py` gains `SPAM_CROPS`, `GRID_CROPS`, `ANIMALS`, the grid's shape and `grid_code`/`grid_value`,
  and nine more crops in `CROPS` (tomatoes, citrus, other fruit, cereals, roots, oil and fibre crops).
- New setting `farm_grid_fetch`.

## 1.20.0 (2026-12-02)

- `airport_traffic` gains `intl_passengers` (passengers on international flights) and `flights`
  (commercial passenger flights a year, take-offs and landings), from Eurostat and from files
  saved by hand that have them; empty in warehouses built before 1.20.0.
- airport_traffic stage_version 2: Eurostat figures are now the total over all types of
  schedule (each airport-year used to keep the 'unknown schedule' cell, nearly always 0), and
  `name` is filled from Eurostat's airport labels.
- `transport.yaml` gains `lane_watch`: the main sea lanes, the way round each one and words that
  match crowd questions, for Sea lane watch.
- New settings `risk_watch` and `risk_watch_forecast` (Port watch and Sea lane watch).

## 1.19.0 (2026-12-01)

- New table `port_weather`: daily highest gust, rain and wave height at ports (new source
  port_weather, Open-Meteo history).
- New tables made by the build: `port_strikes` (port strikes and lockouts from the new catalogue
  `port_labour.yaml` and from ACLED) and `port_cause_weeks` (each port's week with the strike,
  storm, wind, swell, rain and holiday days it held and the calls short of normal).
- `traffic_impacts` gains rows with origin `strikes` and hazard `strike` (no column change).
- New catalogue `port_labour.yaml`: port strikes since 2019 and port labour agreements with
  their end dates, for Strike watch.
- Absent before 1.19.0; readers should treat them as empty.

## 1.18.0 (2026-11-29)

- `polities` gains `seshat_id`: Seshat's id for the state, from Cliopatria (several
  separated by ';'); empty in warehouses built before 1.18.0 (cliopatria stage_version 2
  restages it).
- New table `weapon_presence`: which states had which military technologies (bronze, iron,
  crossbows, gunpowder artillery, hand guns...), from the new source seshat_military
  (Seshat's public API). Absent before 1.18.0; readers should treat it as empty.
- New catalogue `weapons.yaml`: weapons through time (levels, lanes, first known use and
  spread by region, nuclear states, turning-point battles, the Aotearoa section).

## Unreleased (no schema change)

- New geo layers `historic_places` (castles, forts, palaces, pā and cathedrals from
  Wikidata, with built / ruin / gone years and the Heritage New Zealand List number) and
  `historic_outlines` (their outlines from OpenStreetMap), from new sources historic_places
  and osm_historic_sites. Rows go in the existing `geo_features` table.

## 1.17.0 (2026-11-25)

- New table `port_goods`: what goes through each port by kind of goods and by partner
  country (Stats NZ, Eurostat, UK DfT, US Census, Australia BITRE), tied to IMF PortWatch
  ports where the names agree. New sources statsnz_port_trade, eurostat_port_goods,
  dft_port_freight, census_port_trade and bitre_sea_freight. Absent before 1.17.0; readers
  should treat it as empty.

## 1.16.0 (2026-11-25)

- New tables `port_daily` (ship calls a day by ship type and tonnes at every port),
  `port_links` (ship connections between ports), `port_disruptions` (PortWatch's
  disasters and the ports they reached), and two made by the build: `traffic_weekly`
  (ports and chokepoints each week against normal) and `traffic_impacts` (what each event
  did to a port or chokepoint). All absent before 1.16.0; readers should treat them as empty.

## 1.15.0 (2026-11-25)

- New table `history_rulers`: rulers with their post, the state it was over (Wikidata id
  and name) and the years held (wikidata_history). Absent before 1.15.0; readers should
  treat it as empty.
- `history_events` gains kinds `built`, `city`, `religion` and `writing` (things begun,
  dated by when they began).
- New catalogue `beginnings.yaml`: religions, writing systems and languages typed in with
  a year and a place, and `ruler_states`, which states' rulers count for which borders.

## 1.14.0 (2026-11-24)

- New table `layer_items`: every item of the map's dot layers with its country, size figure
  and category (spec in `worldmodel_contract.layer_details`). Absent before 1.14.0; readers
  should treat it as empty.
- New source: map_layers (counted by the build), with indicators `map_<layer>_count`,
  `map_<layer>_per_m` and, where the layer has a size figure, `map_<layer>_<size>`.

## 1.13.0 (2026-11-23)

- New tables `pundits` (named forecasters on Prediction Archive, with their graded counts
  and accuracy) and `pundit_calls` (their calls: outcome, dates, the words used, the
  grader's reasoning, countries named). Both absent before 1.13.0; readers should treat
  them as empty.
- New source: prediction_archive (pages saved by hand).

## 1.12.0 (2026-11-21)

- New tables `conflict_events` (located events from UCDP GED, UCDP Candidate and ACLED),
  `war_losses` (seen and claimed losses by war, side, category, status and day),
  `war_areas` (land held by day), `sanction_counts` and `sanction_listings`
  (OpenSanctions), `military_strength` (Global Firepower by edition) and `arms_deals`
  (SIPRI). All absent before 1.12.0; readers should treat them as empty.
- Event kind `outage` (internet outages and shutdowns: IODA, Cloudflare Radar, KeepItOn).
- `geo_features` layer `front_line` (DeepState, feature_id `<war>:<day>`).
- New module `osint` and catalogue `wars.yaml`.
- New sources: ucdp_ged, ucdp_candidate, acled, oryx, ua_claimed_losses, deepstate,
  kiel_ukraine, ioda, cloudflare_radar, keepiton, opensanctions, gfp, sipri_arms; owid
  adds `nuclear_warheads`.
- `local`: settings `live_military_planes`, `conflict_events_fetch`, `acled_on`,
  `acled_from_year`, `wars_fetch`, `oryx_backfill`, `outages_fetch`, `ioda_from_year`,
  `sanctions_now_fetch`, `gfp_fetch`, `gfp_pages_per_refresh`.

## 1.5.1 (2026-11-01)

No change to the warehouse tables, so existing warehouses stay readable.

- New catalogue `topics.yaml` (`catalogue.topics()`): topic pages with an
  introduction, a map indicator and their indicators in order.
- New module `forecast`: statistical forecasts of yearly series (five simple
  models scored by a rolling back-test, 80% and 95% ranges from its misses).
- New sources: oecd_eo and wb_gep (further sources of `gdp_growth`, and for the
  OECD `inflation`; one vintage per edition, years from the edition's year on
  are projections, status P), eurostat_ai, anthropic_aei and ms_ai_diffusion
  (AI use by country: `ai_use_enterprises`, `ai_claude_use_per_capita_index`,
  `ai_claude_use_share`, `ai_use_population`).
- `cohort.Levers.hold_fertility`: fertility held at its base-year level.
- `local`: settings `forecast_horizon`, `forecast_ranges`, `forecast_official`.

## 1.5.0 (2026-10-30)

- New table `layers`: map overlays (tectonic plate boundaries, active faults,
  volcanoes, earthquakes of magnitude 6 and over), one row per layer with its
  features as a GeoJSON FeatureCollection. Key `layer_id`.
- New sources with their own indicators: bis, oecd, dallas_fed_ihpd, imf_gdd
  (house prices, price-to-income, household debt), un_ims and unhcr (migrants
  in and out, refugees; by country of origin in `breakdown` as origin=<entity>),
  wittgenstein and undp_hdr (schooling, human development), idea_turnout (voter
  turnout); map layers from plates_bird, gem_faults, gvp_volcanoes and
  usgs_earthquakes.
- World Bank: income per person in local currency is a main series
  (`gni_per_capita_lcu`, `gdp_per_capita_lcu`).

## 1.4.0 (2026-10-30)

- `events.color`: a colour the source gives an event, as #RRGGBB. Leaders'
  terms from Wikidata now carry their party in `detail` and the party's
  colour in `color`, for charts coloured by governing party.
- `local`: settings `party_colours` and `party_office`.

## 1.3.0 (2026-10-30)

- New table `events`: dated events and episodes per country (elections, leaders,
  coups, conflicts, crises, sporting events, disasters, epidemics, notable
  episodes, recessions and booms worked out from the data). Key
  (event_id, entity_id); `EVENT_KINDS` and `DATE_PRECISIONS` list the values.
- Catalogues: `notable_episodes.csv` (curated, with sources) and
  `episode_rules.yaml` (how episodes are worked out); new sources
  powell_thyne, ucdp_acd, emdat and notable.
- `catalogue.country_by_name(name, on)`: a country from its name on a date,
  for sources that name countries instead of coding them.
- `local`: settings `events_on_charts`, `event_kinds`, `disaster_min_deaths`,
  `problem_banner`; `problems()` groups the refresh log into distinct problems.

## 1.2.0 (2026-10-30)

- New table `texts`: text about countries (CIA World Factbook fields for every
  edition 1990-2025, Wikidata facts), one row per field.
- New sources `cia_factbook`, `wikidata`, `wikipedia`; crosswalk scheme `fips`
  for the Factbook's World (XX) and EU (EE).

## 1.1.0 (2026-10-30)

- `indicators.default_on`: whether an indicator starts switched on. Indicators
  that sources list themselves (every World Bank WDI series) are added to the
  table, most switched off.
- Entity type `income_group`; crosswalk schemes `wdi` and `owid`.

## 1.0.0 (2026-10-29)

First version: observations, aggregates, series view, catalogues, vintages,
build checks and meta; named streams; driver graph format.
