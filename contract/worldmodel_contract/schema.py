"""Warehouse schema: the tables the data side writes and the app reads.

The version follows semver. The app accepts a warehouse whose major version
matches its own and whose minor version is at least the one it needs; a
patch difference never matters. Bump the major version for any change that
removes or renames a column, the minor version for added tables or columns.
"""

from __future__ import annotations

from dataclasses import dataclass

SCHEMA_VERSION = "1.26.0"

# Status codes in observations.status / series.status
STATUS_ESTIMATE = "E"  # observed or estimated by the source
STATUS_PROJECTION = "P"  # the source's own projection or forecast
STATUS_OURS = "I"  # our estimate where the source has no value (series_filled only; see estimates.py)

# Variant labels in observations.variant / series.variant
VARIANT_CENTRAL = "central"
VARIANTS = ("central", "low", "high", "lower80", "upper80", "lower95", "upper95")

# Period frequencies in the freq column; period_start is the first day.
FREQUENCIES = ("A", "Q", "M", "D")

# Kinds of dated event in the events table, in the order the app lists them.
EVENT_KINDS = {
    "independence": "Independence and statehood",
    "election": "Elections",
    "leader": "Heads of state and government",
    "coup": "Coups",
    "conflict": "Wars and armed conflicts",
    "crisis": "Banking and debt crises",
    "recession": "Recessions",
    "boom": "Booms",
    "inflation": "Inflation spikes",
    "debt": "Debt surges",
    "sport": "Major sporting events",
    "disaster": "Disasters and extreme weather",
    "epidemic": "Epidemics and pandemics",
    "animal_disease": "Animal disease outbreaks",
    "pest": "Pests, weeds and plant diseases arriving",
    "pollution": "Pollution disasters and smoke across borders",
    "notable": "Notable episodes",
    "episode": "Big episodes (Shocks and crises)",
    "un": "United Nations: Security Council seats, vetoes and resolutions",
    "sanction": "Sanctions",
    "imf": "IMF lending programmes",
    "trade_dispute": "WTO trade disputes",
    "treaty": "Treaties joined",
    "court": "International court cases",
    "summit": "Summits hosted",
    "crisiswatch": "CrisisWatch monthly ratings",
    "holiday": "Public holidays",
    "law": "Laws and rules changed",
    "transport": "Air, sea and rail accidents",
    "infrastructure": "Cables, pipelines, canals and shipping cut or blocked",
    "outage": "Internet outages and shutdowns",
    "user": "Your milestones",
}
# How exact an event's dates are: a year-only date is stored as 1 January (start) or 31 December (end).
DATE_PRECISIONS = ("day", "month", "year")


@dataclass(frozen=True)
class Table:
    name: str
    columns: dict[str, str]
    key: tuple[str, ...] = ()
    description: str = ""


OBSERVATION_COLUMNS = {
    "entity_id": "VARCHAR",
    "indicator_id": "VARCHAR",
    "period_start": "DATE",
    "freq": "VARCHAR",
    "breakdown": "VARCHAR",
    "variant": "VARCHAR",
    "source_id": "VARCHAR",
    "vintage": "VARCHAR",
    "value": "DOUBLE",
    "status": "VARCHAR",
}

OBSERVATION_KEY = ("entity_id", "indicator_id", "period_start", "freq", "breakdown", "variant", "source_id", "vintage")

TABLES: dict[str, Table] = {
    t.name: t
    for t in [
        Table("meta", {"key": "VARCHAR", "value": "VARCHAR"}, ("key",),
              "Build stamp: schema_version, build_id, built_at, builder."),
        Table("entities", {
            "entity_id": "VARCHAR", "name": "VARCHAR", "short_name": "VARCHAR", "type": "VARCHAR",
            "iso3": "VARCHAR", "iso2": "VARCHAR", "m49": "VARCHAR", "valid_from": "DATE", "valid_to": "DATE",
            "synonyms": "VARCHAR", "description": "VARCHAR",
        }, ("entity_id",), "Countries, historical states, regions and blocs."),
        Table("entity_codes", {
            "entity_id": "VARCHAR", "scheme": "VARCHAR", "code": "VARCHAR", "valid_from": "DATE",
            "valid_to": "DATE",
        }, ("scheme", "code", "valid_from"), "Crosswalk from each source's codes to entity ids."),
        Table("memberships", {
            "group_id": "VARCHAR", "member_id": "VARCHAR", "valid_from": "DATE", "valid_to": "DATE",
            "source": "VARCHAR", "verified": "VARCHAR",
        }, ("group_id", "member_id", "valid_from"), "Group membership over time."),
        Table("subdivisions", {
            "entity_id": "VARCHAR", "parent_id": "VARCHAR", "level": "VARCHAR", "code": "VARCHAR",
        }, ("entity_id",), "Areas inside a country (entities of type subnational), with the country they are in: "
            "New Zealand's 16 regions (level region, code the Stats NZ regional council code), the US states and DC "
            "(level state, parent USA, code the FIPS state code) and US counties (level county, parent their state, "
            "code the 5-digit FIPS code). Absent in warehouses built before 1.7.0."),
        Table("successions", {
            "predecessor_id": "VARCHAR", "successor_id": "VARCHAR", "date": "DATE", "kind": "VARCHAR",
        }, ("predecessor_id", "successor_id"), "Splits, mergers and dissolutions of states."),
        Table("indicators", {
            "indicator_id": "VARCHAR", "name": "VARCHAR", "description": "VARCHAR", "synonyms": "VARCHAR",
            "domain": "VARCHAR", "unit": "VARCHAR", "decimals": "INTEGER", "frequency": "VARCHAR",
            "breakdowns": "VARCHAR", "agg_method": "VARCHAR", "agg_weight": "VARCHAR",
            "agg_numerator": "VARCHAR", "agg_denominator": "VARCHAR", "agg_multiplier": "DOUBLE",
            "bound_min": "DOUBLE", "bound_max": "DOUBLE", "default_on": "BOOLEAN",
        }, ("indicator_id",), "Indicator catalogue: the contract's own, plus indicators a source lists itself "
            "(every World Bank WDI series, say), which start switched off."),
        Table("indicator_sources", {
            "indicator_id": "VARCHAR", "source_id": "VARCHAR", "series": "VARCHAR", "scale": "DOUBLE",
            "rank": "INTEGER", "notes": "VARCHAR",
        }, ("indicator_id", "source_id"), "Which source series feed each indicator, ranked."),
        Table("sources", {
            "source_id": "VARCHAR", "name": "VARCHAR", "short_name": "VARCHAR", "publisher": "VARCHAR",
            "url": "VARCHAR", "licence": "VARCHAR", "licence_url": "VARCHAR", "commercial_use": "BOOLEAN",
            "cadence": "VARCHAR", "attribution": "VARCHAR", "status": "VARCHAR", "default_rank": "INTEGER",
        }, ("source_id",), "Data sources with licence and cadence."),
        Table("vintages", {
            "source_id": "VARCHAR", "vintage": "VARCHAR", "release": "VARCHAR", "retrieved_at": "TIMESTAMP",
            "sha256": "VARCHAR", "row_count": "BIGINT", "origin": "VARCHAR", "is_latest": "BOOLEAN",
        }, ("source_id", "vintage"), "Every ingested release of every source."),
        Table("observations", OBSERVATION_COLUMNS, OBSERVATION_KEY,
              "Every value from every vintage, in one long table, as the sources published it."),
        Table("aggregates", {
            **OBSERVATION_COLUMNS,
            "is_aggregate": "BOOLEAN",
            "coverage": "DOUBLE",
            "members_total": "INTEGER",
            "members_reporting": "INTEGER",
            "members_estimated": "INTEGER",
            "value_sourced": "DOUBLE",
            "status_sourced": "VARCHAR",
            "coverage_sourced": "DOUBLE",
            "members_sourced": "INTEGER",
        }, OBSERVATION_KEY,
            "Region and bloc values computed from the latest vintage of member countries, by each "
            "indicator's aggregation rule (or, for an indicator with none, an average weighted by GDP for "
            "shares of GDP and by people for per-person figures), where the source publishes no value for that "
            "group itself. coverage is the share of the group's population living in members that reported. "
            "value, status, coverage and members_reporting count our estimates for members too "
            "(members_estimated of them); the *_sourced columns count sourced values only. Estimate columns "
            "absent before 1.24.0."),
        Table("estimates", {
            **OBSERVATION_COLUMNS,
            "method": "VARCHAR", "from_year": "INTEGER", "from_value": "DOUBLE", "to_year": "INTEGER",
            "to_value": "DOUBLE", "other_source": "VARCHAR", "other_change": "DOUBLE",
        }, ("entity_id", "indicator_id", "period_start"),
            "Our estimates for countries' missing years (status I; rules in estimates.py): method between "
            "(a straight line from from_year/from_value to to_year/to_value, same source) or second_source "
            "(other_source's change other_change since from_year, applied to from_value). Never where the "
            "first-ranked source has a value. Absent before 1.24.0."),
        Table("series", {
            **OBSERVATION_COLUMNS,
            "is_aggregate": "BOOLEAN",
            "coverage": "DOUBLE",
            "members_total": "INTEGER",
            "members_reporting": "INTEGER",
            "members_estimated": "INTEGER",
            "how": "VARCHAR",
        }, OBSERVATION_KEY,
            "View. The latest vintage of each source as published, plus aggregates from members' sourced "
            "values (members_estimated 0, how empty)."),
        Table("series_filled", {
            **OBSERVATION_COLUMNS,
            "is_aggregate": "BOOLEAN",
            "coverage": "DOUBLE",
            "members_total": "INTEGER",
            "members_reporting": "INTEGER",
            "members_estimated": "INTEGER",
            "how": "VARCHAR",
        }, OBSERVATION_KEY,
            "View. What the app shows by default: series plus our estimates (status I, how says how each was "
            "made) and group figures with members filled. Absent before 1.24.0."),
        Table("texts", {
            "entity_id": "VARCHAR", "source_id": "VARCHAR", "vintage": "VARCHAR", "edition": "INTEGER",
            "section": "VARCHAR", "field": "VARCHAR", "field_key": "VARCHAR", "content": "VARCHAR",
            "position": "BIGINT",
        }, ("entity_id", "source_id", "edition", "position"),
            "Text about countries from the latest vintage of each source that has some: every field of every "
            "CIA World Factbook edition (edition = its year), Wikidata facts (edition empty). field is the name "
            "as published, field_key one that stays the same across editions, position the order on the page."),
        Table("layers", {
            "layer_id": "VARCHAR", "name": "VARCHAR", "description": "VARCHAR", "kind": "VARCHAR",
            "source_id": "VARCHAR", "vintage": "VARCHAR", "feature_count": "INTEGER", "geojson": "VARCHAR",
        }, ("layer_id",),
            "Map overlays from the latest vintage of their source: plate boundaries, active faults, volcanoes and "
            "earthquakes. kind is line or point; geojson holds the layer's features as one FeatureCollection, with "
            "their properties trimmed to what the map shows."),
        Table("cities", {
            "city_id": "VARCHAR", "name": "VARCHAR", "ascii_name": "VARCHAR", "synonyms": "VARCHAR", "country_id": "VARCHAR",
            "admin1": "VARCHAR", "lat": "DOUBLE", "lon": "DOUBLE", "population": "DOUBLE", "capital": "VARCHAR",
            "feature_code": "VARCHAR", "timezone": "VARCHAR", "elevation": "DOUBLE", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("city_id",),
            "Places of 15,000 people or more (GeoNames). capital is national, regional or empty. Made by the build "
            "(worldmodel_data.cities); absent in warehouses built before it (the app shows none)."),
        Table("city_series", {
            "city_id": "VARCHAR", "indicator_id": "VARCHAR", "period_start": "DATE", "source_id": "VARCHAR",
            "vintage": "VARCHAR", "value": "DOUBLE", "status": "VARCHAR", "source_name": "VARCHAR",
        }, ("city_id", "indicator_id", "period_start", "source_id"),
            "Figures about cities from the latest vintage of each source (indicators in worldmodel_contract.cities), "
            "each matched to a city; source_name is the name the source used."),
        Table("places", {
            "place_id": "VARCHAR", "kind": "VARCHAR", "subkind": "VARCHAR", "name": "VARCHAR", "country_id": "VARCHAR",
            "city_id": "VARCHAR", "city_name": "VARCHAR", "lat": "DOUBLE", "lon": "DOUBLE", "founded": "DATE", "url": "VARCHAR",
            "facts": "VARCHAR", "size": "DOUBLE", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("place_id",),
            "Things with a location in a country, from the latest vintage of their source: metro and rail systems "
            "(kind transit), universities and companies. city_id is the nearest city of the same country within "
            "40 km (or the one named city_name); facts is a JSON object of the kind's figures; size is what the app "
            "sorts by: yearly passengers or length for a system, students for a university, revenue in US dollars "
            "for a company (worked out by the build from the World Bank's exchange rate). Absent in warehouses built "
            "before 1.6.0."),
        Table("events", {
            "event_id": "VARCHAR", "entity_id": "VARCHAR", "source_id": "VARCHAR", "vintage": "VARCHAR",
            "kind": "VARCHAR", "subkind": "VARCHAR", "title": "VARCHAR", "start_date": "DATE", "end_date": "DATE",
            "precision": "VARCHAR", "size": "DOUBLE", "size_unit": "VARCHAR", "deaths": "DOUBLE",
            "affected": "DOUBLE", "damage_usd": "DOUBLE", "place": "VARCHAR", "url": "VARCHAR", "detail": "VARCHAR",
            "color": "VARCHAR",
        }, ("event_id", "entity_id"),
            "Dated events and episodes per country: elections, leaders' terms, coups, conflicts, crises, sporting "
            "events and disasters from their sources, recessions and booms worked out from the data (source "
            "worldmodel), and the curated notable episodes. kind is one of EVENT_KINDS; an event with several "
            "countries (a co-hosted World Cup) has a row for each. end_date is empty for a one-day event or one "
            "still going; size is the event's own measure (magnitude, cumulative fall in GDP, peak inflation) "
            "in size_unit. For a leader's term, detail is their party and color the party's colour (#RRGGBB) "
            "where Wikidata has one."),
        Table("long_series", {
            "entity_id": "VARCHAR", "series_id": "VARCHAR", "year": "INTEGER", "value": "DOUBLE",
            "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("entity_id", "series_id", "year"),
            "Figures over centuries for the Long history page (series in worldmodel_contract history.yaml): "
            "population since 10,000 BC, GDP per person since AD 1 and others. year is a whole number, negative "
            "for BC. Absent in warehouses built before 1.8.0."),
        Table("polities", {
            "polity_key": "VARCHAR", "name": "VARCHAR", "from_year": "INTEGER", "to_year": "INTEGER",
            "area_km2": "DOUBLE", "composite": "BOOLEAN", "components": "VARCHAR", "member_of": "VARCHAR",
            "wikipedia": "VARCHAR", "wikidata": "VARCHAR", "region": "VARCHAR", "lat": "DOUBLE", "lon": "DOUBLE",
            "west": "DOUBLE", "south": "DOUBLE", "east": "DOUBLE", "north": "DOUBLE", "geojson": "VARCHAR",
            "seshat_id": "VARCHAR", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("polity_key",),
            "States and empires with their borders, one row per stretch of years (from_year to to_year, "
            "inclusive) with unchanged borders (Cliopatria). Composite rows (names in brackets) join an empire's "
            "parts; a part names its composite in member_of. region is one of history.yaml's regions, by the "
            "centre of the largest piece. geojson is the simplified geometry. seshat_id is Seshat's id for the "
            "state (several separated by ';'), empty where Cliopatria gives none; since 1.18.0. Absent before 1.8.0."),
        Table("weapon_presence", {
            "polity": "VARCHAR", "polity_name": "VARCHAR", "polity_from": "INTEGER", "polity_to": "INTEGER",
            "tech": "VARCHAR", "value": "VARCHAR", "sure": "VARCHAR", "uncertain": "BOOLEAN", "year_from": "INTEGER",
            "year_to": "INTEGER", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("polity", "tech", "year_from"),
            "Military technologies by state (Seshat Global History Databank, source seshat_military): polity is "
            "Seshat's id (as in polities.seshat_id) with its name and years; tech is the Seshat variable (bronzes, "
            "irons, crossbows, handheld-firearms...); value is present, absent, unknown and the like; sure is "
            "recorded, inferred or suspected; year_from and year_to, when set, narrow the value to part of the "
            "state's life. Absent before 1.18.0."),
        Table("ohm_states", {
            "osm_id": "BIGINT", "name": "VARCHAR", "name_en": "VARCHAR", "admin_level": "INTEGER",
            "border_type": "VARCHAR", "start_date": "VARCHAR", "end_date": "VARCHAR", "from_dec": "DOUBLE",
            "to_dec": "DOUBLE", "wikidata": "VARCHAR", "wikipedia": "VARCHAR", "start_event": "VARCHAR",
            "end_event": "VARCHAR", "end_note": "VARCHAR", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("osm_id",),
            "OpenHistoricalMap's countries (admin_level 2) and empires and unions (1), one row per boundary "
            "relation (osm_id) with unchanged borders: name (its own language), name_en, border_type (kingdom, "
            "colony, empire...), start_date and end_date as OpenHistoricalMap writes them (YYYY, YYYY-MM or "
            "YYYY-MM-DD, negative years astronomical), from_dec and to_dec the same as decimal years (to_dec empty "
            "while it lasts), the events that began and ended it and end_note (what became of it). The border lines "
            "themselves come from OpenHistoricalMap's vector tiles. Absent before 1.26.0."),
        Table("history_events", {
            "event_id": "VARCHAR", "kind": "VARCHAR", "title": "VARCHAR", "year": "INTEGER", "end_year": "INTEGER",
            "month": "INTEGER", "day": "INTEGER", "lat": "DOUBLE", "lon": "DOUBLE", "place": "VARCHAR",
            "entity_id": "VARCHAR", "region": "VARCHAR", "deaths": "DOUBLE", "size": "DOUBLE", "size_unit": "VARCHAR",
            "links": "INTEGER", "url": "VARCHAR", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("event_id",),
            "Events far back in time for the Long history page: wars, battles, sieges, epidemics, famines, "
            "revolutions and treaties (Wikidata, links = Wikipedias with an article) and earthquakes, eruptions "
            "and tsunamis (NOAA; size is magnitude, VEI or wave height). year is negative for BC. Since 1.15.0 also "
            "things begun, dated by when they began: built (famous buildings and great works), city (founded), "
            "religion and writing (Wikidata). Absent before 1.8.0."),
        Table("history_rulers", {
            "ruler_key": "VARCHAR", "person": "VARCHAR", "name": "VARCHAR", "post": "VARCHAR", "over_qid": "VARCHAR",
            "over_name": "VARCHAR", "from_year": "INTEGER", "to_year": "INTEGER", "links": "INTEGER", "url": "VARCHAR",
            "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("ruler_key",),
            "Rulers (Wikidata): people who held a king's, queen's, emperor's, pharaoh's or other monarch's post "
            "(post), over a state (over_qid, its Wikidata id, and over_name), from_year to to_year (empty when "
            "Wikidata has no end). person is the ruler's Wikidata id; links the Wikipedias with an article. "
            "Absent before 1.15.0."),
        Table("zone_grids", {
            "period": "VARCHAR", "scenario": "VARCHAR", "width": "INTEGER", "height": "INTEGER", "grid": "BLOB",
            "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("period", "scenario"),
            "Köppen-Geiger climate zones (Beck et al. 2023) as grids: one byte per cell (0 = sea or no data, 1-30 "
            "the zones in catalogue order), rows from 90°N, columns from 180°W, zlib-compressed. period is "
            "1901-1930 ... 2071-2099; scenario is historical, ssp126, ssp245 or ssp585. Absent before 1.9.0."),
        Table("farm_grids", {
            "item": "VARCHAR", "kind": "VARCHAR", "unit": "VARCHAR", "band": "INTEGER", "width": "INTEGER",
            "height": "INTEGER", "band_rows": "INTEGER", "scale": "DOUBLE", "total": "DOUBLE", "grid": "BLOB",
            "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("item", "band"),
            "Where crops are grown and farm animals kept, as grids of 5 arc-minute squares (about 10 km; width "
            "4320, height 2160, rows from 90°N, columns from 180°W) cut into bands of band_rows rows (band 0 the "
            "northernmost). item is a crop id (contract crops.GRID_CROPS: hectares of the crop's land in the "
            "square, MapSPAM 2020 physical area) or an animal id (crops.ANIMALS: head in the square, GLW 4 2020); "
            "kind crop or animal; unit ha or head. grid: one byte a square, zlib-compressed, 0 none, else "
            "crops.grid_value(code). Two more items: _top_crop (1 + the index in GRID_CROPS of the crop with the "
            "most land) and _top_animal (1 + the index in ANIMALS of the most livestock units). scale is the "
            "item's busiest squares' density (95th centile of amount per km² where there is any), total its "
            "world total. Absent before 1.21.0."),
        Table("land_grids", {
            "grid": "VARCHAR", "year": "INTEGER", "band": "INTEGER", "width": "INTEGER", "height": "INTEGER",
            "band_rows": "INTEGER", "x0": "DOUBLE", "y1": "DOUBLE", "cell": "DOUBLE", "crs": "VARCHAR", "data": "BLOB",
            "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("grid", "year", "band"),
            "Land cover drawn onto squares, one byte a square, for counting any area over the survey years. grid "
            "nz_lcdb: New Zealand's Land Cover Database (class codes as contract land.LCDB_CLASSES, 0 none) on 200 m "
            "squares in NZTM2000 (crs EPSG:2193); x0 is the west edge and y1 the north edge in metres, cell the "
            "square's size, width x height squares in bands of band_rows rows (band 0 the northernmost), data "
            "zlib-compressed bytes; bands with nothing in them are left out. Absent before 1.22.0."),
        Table("weather_grids", {
            "measure": "VARCHAR", "year": "INTEGER", "month": "INTEGER", "band": "INTEGER", "width": "INTEGER",
            "height": "INTEGER", "band_rows": "INTEGER", "scale": "DOUBLE", "grid": "BLOB",
            "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("measure", "year", "month", "band"),
            "Weather by month on half-degree squares (contract weather_grid: rain, temperature, snow, sunshine, "
            "soil moisture, wind, humidity from the ERA5 monthly means, and the SPEI-3 drought index). width 720 columns from 0°E, "
            "height 361 rows from 90°N, cut into bands of band_rows rows (band 0 the northernmost); grid holds "
            "int16 numbers (value = number x scale, -32768 none), zlib-compressed. year 0 is the month's "
            "1991-2020 normal. Absent before 1.25.0."),
        Table("protected_areas", {
            "wdpa_id": "VARCHAR", "name": "VARCHAR", "designation": "VARCHAR", "iucn_cat": "VARCHAR",
            "entity_id": "VARCHAR", "marine": "VARCHAR", "area_km2": "DOUBLE", "year": "INTEGER", "lat": "DOUBLE",
            "lon": "DOUBLE", "west": "DOUBLE", "south": "DOUBLE", "east": "DOUBLE", "north": "DOUBLE", "geojson": "VARCHAR",
            "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("wdpa_id",),
            "Protected areas from the World Database on Protected Areas: 10 km² or more, and every one in New "
            "Zealand, with simplified shapes. marine is 0 (land), 1 (land and sea) or 2 (sea); year is when it was "
            "protected. Absent before 1.9.0."),
        Table("species_status", {
            "entity_id": "VARCHAR", "scientific_name": "VARCHAR", "category": "VARCHAR", "year": "INTEGER",
            "url": "VARCHAR", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("entity_id", "scientific_name"),
            "Species extinct, extinct in the wild or critically endangered in a country (IUCN Red List; New Zealand, "
            "Australia, the United States and the United Kingdom). Absent before 1.9.0."),
        Table("pest_presence", {
            "pest_code": "VARCHAR", "pest_name": "VARCHAR", "entity_id": "VARCHAR", "state": "VARCHAR",
            "status": "VARCHAR", "present": "BOOLEAN", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("pest_code", "entity_id", "state"),
            "Where each pest on nature.yaml's watch list is found (EPPO): status as EPPO words it, present when it "
            "is there (present or transient). state is a state or province, or empty for the whole country. "
            "Absent before 1.9.0."),
        Table("geo_features", {
            "layer_id": "VARCHAR", "feature_id": "VARCHAR", "name": "VARCHAR", "rank": "INTEGER", "props": "VARCHAR",
            "countries": "VARCHAR", "west": "DOUBLE", "south": "DOUBLE", "east": "DOUBLE", "north": "DOUBLE",
            "geojson": "VARCHAR", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("layer_id", "feature_id"),
            "Lines and areas too big for one map layer, sent by the box in view: rivers (HydroRIVERS, rank = the flow "
            "order it shows from, 1 biggest, sooner for a well-known river; props.order is its flow order), river_names (Natural Earth), basins (HydroBASINS, whole river basins; props has area, "
            "shares by country, of_country, flow, transboundary), waterways, cables (TeleGeography), gas_pipelines, "
            "oil_pipelines (Global Energy Monitor). countries is a comma list of entity ids; props is JSON. "
            "Absent before 1.10.0."),
        Table("port_traffic", {
            "port_id": "VARCHAR", "entity_id": "VARCHAR", "year": "INTEGER", "month": "INTEGER", "calls": "DOUBLE",
            "import_t": "DOUBLE", "export_t": "DOUBLE", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("port_id", "year", "month"),
            "Ship calls and estimated tonnes unloaded and loaded at each port a month (IMF PortWatch, from 2019). "
            "Absent before 1.10.0."),
        Table("chokepoint_traffic", {
            "chokepoint_id": "VARCHAR", "name": "VARCHAR", "day": "DATE", "transits": "DOUBLE", "tankers": "DOUBLE",
            "container": "DOUBLE", "dry_bulk": "DOUBLE", "cargo": "DOUBLE", "capacity": "DOUBLE",
            "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("chokepoint_id", "day"),
            "Ships through each shipping chokepoint a day, by type, and their capacity in tonnes (IMF PortWatch, "
            "from 2019). Absent before 1.10.0."),
        Table("port_daily", {
            "port_id": "VARCHAR", "entity_id": "VARCHAR", "day": "DATE", "calls": "DOUBLE", "container": "DOUBLE",
            "dry_bulk": "DOUBLE", "general_cargo": "DOUBLE", "roro": "DOUBLE", "tanker": "DOUBLE", "import_t": "DOUBLE",
            "export_t": "DOUBLE", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("port_id", "day"),
            "Ship calls a day at each port, split by ship type (container, dry bulk, general cargo, ro-ro, tanker), "
            "and estimated tonnes unloaded and loaded (IMF PortWatch, from 2019). Days with no calls are left out. "
            "Absent before 1.16.0."),
        Table("port_links", {
            "from_port": "VARCHAR", "to_port": "VARCHAR", "transit_days": "DOUBLE", "capacity_at_risk": "DOUBLE",
            "share_at_risk": "DOUBLE", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("from_port", "to_port"),
            "Ship connections between ports (IMF PortWatch spillovers): average sailing days and the capacity a day "
            "at to_port (capacity_at_risk, tonnes) and its share (share_at_risk, 0 to 1) that depends on ships from "
            "from_port. Absent before 1.16.0."),
        Table("port_disruptions", {
            "event_id": "VARCHAR", "port_id": "VARCHAR", "name": "VARCHAR", "hazard": "VARCHAR", "alert": "VARCHAR",
            "entity_id": "VARCHAR", "start_date": "DATE", "end_date": "DATE", "lat": "DOUBLE", "lon": "DOUBLE",
            "severity": "VARCHAR", "distance_km": "DOUBLE", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("event_id", "port_id"),
            "Disasters IMF PortWatch tracks (cyclones, earthquakes, floods, droughts, volcanoes, wildfires; alert "
            "level from GDACS) and each port they reached, with its distance. port_id is empty for an event that "
            "reached no port. Absent before 1.16.0."),
        Table("port_goods", {
            "port_key": "VARCHAR", "port_name": "VARCHAR", "port_id": "VARCHAR", "kind": "VARCHAR", "entity_id": "VARCHAR",
            "period": "DATE", "freq": "VARCHAR", "direction": "VARCHAR", "goods": "VARCHAR", "goods_name": "VARCHAR",
            "partner_id": "VARCHAR", "tonnes": "DOUBLE", "value": "DOUBLE", "currency": "VARCHAR",
            "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("port_key", "period", "freq", "direction", "goods", "partner_id"),
            "What goes through each port, from national statistics (Stats NZ, Eurostat, UK DfT, US Census, "
            "Australia BITRE): tonnes and, where given, value in the source's currency, by period (freq M, Q, A or "
            "FY for financial years ending on period), direction (in or out) and either a kind of goods (partner_id "
            "'') or a partner country (goods 'TOTAL'). port_id is the IMF PortWatch port where the names agree; kind "
            "is sea or air. Absent before 1.17.0."),
        Table("traffic_weekly", {
            "place_kind": "VARCHAR", "place_id": "VARCHAR", "entity_id": "VARCHAR", "week": "DATE", "value": "DOUBLE",
            "tonnes": "DOUBLE", "normal": "DOUBLE", "ratio": "DOUBLE",
        }, ("place_kind", "place_id", "week"),
            "Made by the build from port_daily and chokepoint_traffic: ship calls (ports) or transits (chokepoints) "
            "each week (week starts Monday), tonnes, and what is normal for that week: the same weeks of up to three "
            "years before, scaled by how busy the place was in the eight weeks before. ratio is value / normal. "
            "Absent before 1.16.0."),
        Table("traffic_impacts", {
            "impact_id": "VARCHAR", "event_key": "VARCHAR", "origin": "VARCHAR", "title": "VARCHAR", "hazard": "VARCHAR",
            "entity_id": "VARCHAR", "start_date": "DATE", "end_date": "DATE", "place_kind": "VARCHAR",
            "place_id": "VARCHAR", "place_name": "VARCHAR", "base_weekly": "DOUBLE", "worst_pct": "DOUBLE",
            "worst_week": "DATE", "lost_calls": "DOUBLE", "lost_tonnes": "DOUBLE", "recover_days": "INTEGER",
            "catchup_pct": "DOUBLE", "clear": "BOOLEAN", "curve": "VARCHAR",
        }, ("impact_id",),
            "Made by the build: what each event did to the ships at a port or chokepoint, against what was expected "
            "from the eight weeks before (origin portwatch: PortWatch's disruptions and the ports they reached; "
            "events: the app's events that could stop ships, at the ports and straits they name, and wars between "
            "countries, coups and Covid-19 at the country's busiest ports too; strikes: port strikes). hazard is a kind "
            "from porthits.KINDS, entity_id the place's own country. worst_pct is the lowest week against expected, up "
            "to the week after the event's end, lost_calls and lost_tonnes add up the shortfall until recovered (or, if "
            "never, to four weeks after the event), "
            "recover_days counts to the first of two weeks back within 10% (empty if not within 26 weeks), catchup_pct "
            "is the busiest week after. clear is false when the place is too small (under 20 calls a week), the fall is "
            "under 20% or it is within the place's own ups and downs (2.5 times its usual spread from week to week). "
            "Rows for one place with the same worst_week are one fall with several events. curve is JSON: the ratio to "
            "expected for weeks -4 to +16. Absent before 1.16.0."),
        Table("port_weather", {
            "port_id": "VARCHAR", "day": "DATE", "gust_kmh": "DOUBLE", "rain_mm": "DOUBLE", "wave_m": "DOUBLE",
            "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("port_id", "day"),
            "Weather at each port a day (source port_weather, Open-Meteo's history from ERA5 and its marine "
            "archive): the highest wind gust (km/h), the rain (mm) and the highest wave height (m, empty inland or "
            "where the marine archive has none). For your key countries' ports and the world's busiest, from 2019. "
            "port_id is the IMF PortWatch port. Absent before 1.19.0."),
        Table("port_strikes", {
            "strike_id": "VARCHAR", "origin": "VARCHAR", "port_id": "VARCHAR", "port_name": "VARCHAR",
            "entity_id": "VARCHAR", "start_date": "DATE", "end_date": "DATE", "kind": "VARCHAR", "title": "VARCHAR",
            "approx": "BOOLEAN", "ref": "VARCHAR",
        }, ("strike_id", "port_id"),
            "Made by the build: port strikes and lockouts, one row per port reached. origin is list (typed in, "
            "port_labour.yaml) or acled (strikes and protests by dock and port workers within 20 km of the port, "
            "days a week or less apart joined into one). kind is strike, partial or lockout. port_id is the IMF "
            "PortWatch port. Absent before 1.19.0."),
        Table("port_cause_weeks", {
            "port_id": "VARCHAR", "entity_id": "VARCHAR", "week": "DATE", "value": "DOUBLE", "normal": "DOUBLE",
            "lost": "DOUBLE", "strike_days": "INTEGER", "storm_days": "INTEGER", "wind_days": "INTEGER",
            "swell_days": "INTEGER", "rain_days": "INTEGER", "holiday_days": "INTEGER", "cause": "VARCHAR",
        }, ("port_id", "week"),
            "Made by the build: each port's week (from traffic_weekly) with what was going on there: days of strike "
            "or lockout (port_strikes), of a storm, quake or flood PortWatch tracked (port_disruptions), of gusts of "
            "60 km/h or more, waves of 4 m or more and rain of 50 mm or more (port_weather), and of national public "
            "holidays. lost is the calls short of normal (0 when at or above). cause is the first of strike, storm, "
            "weather, holiday that applies, else none. A description of what coincided, not proof of cause. Absent "
            "before 1.19.0."),
        Table("airport_traffic", {
            "airport": "VARCHAR", "name": "VARCHAR", "entity_id": "VARCHAR", "year": "INTEGER", "passengers": "DOUBLE",
            "freight_t": "DOUBLE", "intl_passengers": "DOUBLE", "flights": "DOUBLE", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("airport", "year"),
            "Passengers and freight a year at each airport (Eurostat; files saved by hand for other countries). "
            "airport is the ICAO code where known. intl_passengers is the passengers on international flights and "
            "flights the commercial passenger flights (take-offs and landings) a year; both empty before 1.20.0. "
            "Absent before 1.10.0."),
        Table("crowd_questions", {
            "question_key": "VARCHAR", "site": "VARCHAR", "site_id": "VARCHAR", "title": "VARCHAR", "url": "VARCHAR",
            "kind": "VARCHAR", "category": "VARCHAR", "countries": "VARCHAR", "indicator_id": "VARCHAR",
            "created": "TIMESTAMP", "closes": "TIMESTAMP", "resolved_at": "TIMESTAMP", "status": "VARCHAR",
            "resolution": "VARCHAR", "chance": "DOUBLE", "volume": "DOUBLE", "forecasters": "INTEGER",
            "comments": "INTEGER", "description": "VARCHAR", "options": "VARCHAR", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("question_key",),
            "Questions on Polymarket, Metaculus and Manifold matched to countries (countries: comma list of entity ids) "
            "or one of the read categories. kind is binary, numeric, date or multiple; chance is the latest chance of "
            "yes (0 to 1) for binary ones; status is open, closed or resolved; resolution is yes, no, annulled or the "
            "site's own word. options is JSON (outcomes of a multiple-choice question with their chances). "
            "Absent before 1.11.0."),
        Table("crowd_points", {
            "question_key": "VARCHAR", "at_time": "TIMESTAMP", "chance": "DOUBLE", "lower": "DOUBLE", "upper": "DOUBLE",
            "origin": "VARCHAR", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("question_key", "at_time"),
            "A question's chance (or, for numeric questions, its median with lower and upper quartiles) over time: "
            "origin site is the site's own history, refresh is the app's own save at each refresh, kept for good. "
            "Absent before 1.11.0."),
        Table("crowd_comments", {
            "question_key": "VARCHAR", "comment_id": "VARCHAR", "parent_id": "VARCHAR", "author": "VARCHAR",
            "created": "TIMESTAMP", "votes": "INTEGER", "forecast": "DOUBLE", "text": "VARCHAR",
            "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("comment_id",),
            "Metaculus comments on followed and much-discussed questions, with the author's forecast when the comment "
            "carried one. Absent before 1.11.0."),
        Table("crowd_mine", {
            "question_key": "VARCHAR", "forecaster": "VARCHAR", "at_time": "TIMESTAMP", "chance": "DOUBLE",
            "community": "DOUBLE", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("question_key", "forecaster", "at_time"),
            "Your own Metaculus forecasts (every update), with the community forecast at that moment. forecaster is "
            "the Metaculus user name (a bot account counts as its own forecaster). Absent before 1.11.0."),
        Table("conflict_forecasts", {
            "entity_id": "VARCHAR", "month": "DATE", "deaths": "DOUBLE", "chance_25": "DOUBLE", "kind": "VARCHAR",
            "run": "VARCHAR", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("entity_id", "month", "kind"),
            "ViEWS (Uppsala and PRIO) monthly forecasts of conflict deaths by country for the next three years: deaths "
            "is the predicted number, chance_25 the chance of 25 or more; kind sb is fighting between a state and an "
            "armed group. Absent before 1.11.0."),
        Table("conflict_events", {
            "event_id": "VARCHAR", "entity_id": "VARCHAR", "day": "DATE", "end_day": "DATE", "kind": "VARCHAR",
            "subkind": "VARCHAR", "deaths": "DOUBLE", "deaths_low": "DOUBLE", "deaths_high": "DOUBLE", "civilians": "DOUBLE",
            "lat": "DOUBLE", "lon": "DOUBLE", "place": "VARCHAR", "admin1": "VARCHAR", "actors": "VARCHAR", "note": "VARCHAR",
            "geo_precision": "INTEGER", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("source_id", "event_id"),
            "Located events of fighting and unrest, one row per event: UCDP's Georeferenced Event Dataset (ucdp_ged, "
            "and ucdp_candidate for the months since its last yearly release; deaths is UCDP's best estimate with low "
            "and high) and ACLED (acled; battles, explosions, violence against civilians, protests, riots and strategic "
            "developments; deaths is reported fatalities). kind is one of worldmodel_contract.osint.EVENT_KINDS; "
            "geo_precision 1 is the exact place, larger numbers coarser (a district, a province, the country). "
            "Absent before 1.12.0."),
        Table("war_losses", {
            "war_id": "VARCHAR", "side": "VARCHAR", "day": "DATE", "category": "VARCHAR", "status": "VARCHAR",
            "count": "DOUBLE", "basis": "VARCHAR", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("war_id", "side", "day", "category", "status", "basis"),
            "Running totals of equipment (and claimed personnel) a side has lost in a war of wars.yaml. basis seen is "
            "Oryx (photo or video proof; status destroyed, damaged, abandoned, captured or total); claimed is the other "
            "side's government's figure (status total). category is an id of osint.LOSS_CATEGORIES. Absent before 1.12.0."),
        Table("war_areas", {
            "war_id": "VARCHAR", "day": "DATE", "holder": "VARCHAR", "land_of": "VARCHAR", "area_km2": "DOUBLE",
            "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("war_id", "day", "holder"),
            "Land of one side held by the other, by day (DeepState for Ukraine). The shapes are in geo_features, layer "
            "front_line, feature_id <war_id>:<day>. Absent before 1.12.0."),
        Table("sanction_counts", {
            "target": "VARCHAR", "authority": "VARCHAR", "schema": "VARCHAR", "listed": "INTEGER", "added_365": "INTEGER",
            "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("target", "authority", "schema"),
            "Sanctions in force from OpenSanctions: how many people, companies, ships and aircraft (schema) linked to a "
            "country (target, an entity id) each authority lists (an entity id, eu, un or other), and how many of them it "
            "added in the last 365 days. Absent before 1.12.0."),
        Table("sanction_listings", {
            "os_id": "VARCHAR", "name": "VARCHAR", "schema": "VARCHAR", "targets": "VARCHAR", "authorities": "VARCHAR",
            "first_seen": "DATE", "last_change": "DATE", "identifiers": "VARCHAR", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("os_id",),
            "Each sanctioned person, company, ship or aircraft in OpenSanctions: targets and authorities are comma lists "
            "of entity ids (as in sanction_counts); identifiers keeps ships' IMO and MMSI numbers. Absent before 1.12.0."),
        Table("military_strength", {
            "entity_id": "VARCHAR", "edition": "INTEGER", "measure": "VARCHAR", "value": "DOUBLE", "source_id": "VARCHAR",
            "vintage": "VARCHAR",
        }, ("entity_id", "edition", "measure"),
            "Global Firepower's counts by country and yearly edition (measure ids in osint.GFP_MEASURES; gfp_power_index "
            "is its own score, lower is stronger, method not published). The counts are also yearly series. "
            "Absent before 1.12.0."),
        Table("arms_deals", {
            "supplier": "VARCHAR", "recipient": "VARCHAR", "ordered": "INTEGER", "delivered_from": "INTEGER",
            "delivered_to": "INTEGER", "weapon": "VARCHAR", "description": "VARCHAR", "number": "DOUBLE", "tiv": "DOUBLE",
            "status": "VARCHAR", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, (),
            "SIPRI's trade register of major arms: who supplied what to whom, when ordered and delivered, how many, and "
            "SIPRI's trend-indicator value (tiv, millions, a measure of military capability transferred, not price). "
            "supplier and recipient are entity ids (or a name where SIPRI's is not a country). Absent before 1.12.0."),
        Table("pundits", {
            "predictor_id": "VARCHAR", "name": "VARCHAR", "about": "VARCHAR", "site_rank": "INTEGER", "accuracy": "DOUBLE",
            "correct": "INTEGER", "incorrect": "INTEGER", "indeterminate": "INTEGER", "pending": "INTEGER", "total": "INTEGER",
            "calls_held": "INTEGER", "from_site": "BOOLEAN", "url": "VARCHAR", "seen": "DATE", "source_id": "VARCHAR",
            "vintage": "VARCHAR",
        }, ("predictor_id",),
            "Named forecasters on Prediction Archive and how their calls were graded by the site's AI reader: accuracy is "
            "correct / (correct + incorrect), indeterminate calls left out. from_site is true when the counts are the "
            "site's own (from its ranking or the forecaster's page), false when counted from the calls saved here only. "
            "site_rank is the site's Wilson-score rank. Absent before 1.13.0."),
        Table("pundit_calls", {
            "call_key": "VARCHAR", "prediction_id": "VARCHAR", "predictor_id": "VARCHAR", "predictor": "VARCHAR",
            "title": "VARCHAR", "made": "DATE", "outcome": "VARCHAR", "next_check": "DATE", "evaluated": "DATE",
            "verbatim": "VARCHAR", "reasoning": "VARCHAR", "checked_against": "INTEGER", "source_url": "VARCHAR",
            "source_title": "VARCHAR", "horizon": "VARCHAR", "countries": "VARCHAR", "category": "VARCHAR", "url": "VARCHAR",
            "seen": "DATE", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("call_key",),
            "One forecaster's call on Prediction Archive: outcome is correct, incorrect, indeterminate, pending or empty "
            "(seen only in search results); countries is a comma list of entity ids named in the title. url is the "
            "call's own page when known, else a site search for its title. Absent before 1.13.0."),
        Table("layer_items", {
            "layer_id": "VARCHAR", "item_id": "VARCHAR", "name": "VARCHAR", "entity_id": "VARCHAR", "lat": "DOUBLE",
            "lon": "DOUBLE", "size": "DOUBLE", "category": "VARCHAR", "url": "VARCHAR", "props": "VARCHAR",
            "placed": "BOOLEAN", "source_id": "VARCHAR", "vintage": "VARCHAR",
        }, ("layer_id", "item_id", "entity_id"),
            "Every item of the map's dot layers (hospitals, ports, power plants...; which ones and what their size and "
            "category are: worldmodel_contract.layer_details), one row per item and country (a World Heritage site "
            "shared by two countries has two rows). entity_id is the country the source names, or, where it names "
            "none (placed true), the one the item sits in or within about 20 km of; empty at sea. size is the "
            "layer's size figure (beds, MW, ship calls...) where the source gives one; props is the item's other "
            "properties as JSON. Absent before 1.14.0."),
        Table("source_agreement", {
            "indicator_id": "VARCHAR", "entity_id": "VARCHAR", "year": "INTEGER", "mark": "VARCHAR", "gap": "DOUBLE",
            "in_points": "BOOLEAN", "low": "DOUBLE", "high": "DOUBLE", "independent": "INTEGER", "sources": "VARCHAR",
        }, ("indicator_id", "entity_id", "year"),
            "How far apart the sources are for every country, measure and year with two or more sources' published "
            "estimates (latest vintage, central, annual, from 1960): mark is solid, some, disputed, differ (the sources "
            "count different things) or one (only one independent source, the rest copy it); gap is the spread of the "
            "independent sources as a share of their middle value, or in points where in_points (rates in percent); "
            "sources is JSON [[source_id, value, source it repeats or null], ...] in rank order. Rules: "
            "worldmodel_contract.sureness and catalogues/sureness.yaml. Absent before 1.23.0."),
        Table("build_checks", {
            "check_id": "VARCHAR", "kind": "VARCHAR", "status": "VARCHAR", "detail": "VARCHAR",
        }, ("check_id",), "Validation gate results for this build."),
    ]
}


def parse_version(v: str) -> tuple[int, int, int]:
    major, minor, patch = (int(x) for x in v.split("."))
    return major, minor, patch


def is_compatible(found: str, required: str = SCHEMA_VERSION) -> bool:
    """True if a warehouse stamped `found` can be read by code expecting `required`."""
    f, r = parse_version(found), parse_version(required)
    return f[0] == r[0] and f[1] >= r[1]
