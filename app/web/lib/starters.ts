// The starter layouts in the map page's Layouts menu, in groups (one layout can sit in two; it is kept once).
// Each is an ordinary layout address (as a saved layout), built from the same parts as the URL, plus:
//   at=lng,lat,zoom where the first map looks, or one per map separated by ";" (maps that follow the first leave theirs empty)
//   mo=YYYY-MM the map's month, bl=nato,csto the groups the Alliances and blocs layer shows, hy=1500 the World in year layer's year
// Layers are named by id, so the type checker stops a layout naming a layer that no longer exists; the API's tests check
// that every indicator named here is still made by a source (app/api/tests/test_starters.py).

import {
  CHANGE_COL, DEFAULT, DEFAULT_LINKS, MAP_LAYERS, NO_INDICATOR, panel, toQuery,
  type Layout, type LayerId, type Panel,
} from "@/lib/workspace";

export type StarterGroup = "people" | "economy" | "energy" | "trade" | "conflict" | "hazards" | "live" | "satellite" | "history" | "nz";
export const STARTER_GROUPS: { id: StarterGroup; label: string }[] = [
  { id: "people", label: "People and society" },
  { id: "economy", label: "Economy and money" },
  { id: "energy", label: "Energy, mines and industry" },
  { id: "trade", label: "Trade, shipping and transport" },
  { id: "conflict", label: "Conflict, security and alliances" },
  { id: "hazards", label: "Hazards, weather and climate" },
  { id: "live", label: "Live now" },
  { id: "satellite", label: "Satellite and close-up" },
  { id: "history", label: "History and places" },
  { id: "nz", label: "New Zealand" },
];

export type Starter = {
  name: string; query: string; hint: string; groups: StarterGroup[];
  keys?: string[]; // free keys its layers need (env names, as Data status > Keys lists them)
  maps: number; // how many panels
  style?: string; // its map style or background, for the menu's small print
};

// Layer ids -> the letters the URL uses.
const L = (...ids: LayerId[]): string => ids.map((id) => MAP_LAYERS.find((m) => m.id === id)!.letter).join("");

type P = Partial<Panel> & { layerIds?: LayerId[]; hexIds?: LayerId[] };
type Extra = { at?: string; mo?: string; bl?: string; hy?: number; win?: string };
const DESC: Record<string, string> = { deep: "Deep Water", signal: "Signal", satellite: "satellite", sharp: "sharp aerial", night: "night lights", relief: "relief", landcover: "land cover" };

function make(name: string, groups: StarterGroup[], hint: string, layout: Layout, panels: P[], selection: string[] = [],
  extra: Extra = {}, keys?: string[]): Starter {
  const ps = panels.map(({ layerIds, hexIds, ...p }, i) => panel(`p${i}`, {
    ...p, ...(layerIds ? { layers: L(...layerIds) } : {}), ...(hexIds ? { hx: L(...hexIds) } : {}) }));
  let query = toQuery({ ...DEFAULT, layout, panels: ps, selection, win: extra.win ?? "" });
  const q = new URLSearchParams();
  if (extra.at) q.set("at", extra.at);
  if (extra.mo !== undefined) q.set("mo", extra.mo);
  if (extra.bl) q.set("bl", extra.bl);
  if (extra.hy !== undefined) q.set("hy", String(extra.hy));
  const more = q.toString().replace(/%2C/g, ",").replace(/%3B/g, ";");
  if (more) query += `&${more}`;
  const first = ps[0];
  const style = [first?.ms ? DESC[first.ms] : "", first?.bg ? DESC[first.bg] : ""].filter(Boolean).join(", ") || undefined;
  return { name, groups, hint, query, keys, maps: ps.length, style };
}

// A plain map (no country colours) with layers.
const plain = (p: P): P => ({ view: "map", indicator: NO_INDICATOR, ...p });
const map = (indicator: string, p: P = {}): P => ({ view: "map", indicator, ...p });
const chart = (indicator: string, p: P = {}): P => ({ view: "chart", indicator, ...p });
const own = { ...DEFAULT_LINKS, camera: false }; // a map that looks at its own place

const WORLD = "0,20,1.4";
const NZ = "173,-41,4.6";
const AKL = "174.85,-36.85,9.5";

export const STARTERS: Starter[] = [
  // ---- People and society
  make("Fertility across time", ["people"], "Children per woman on four maps: 1970, 1995, 2023 and the UN's 2050", "4",
    [1970, 1995, 2023, 2050].map((year) => map("tfr", { year }))),
  make("Life expectancy across time", ["people"], "Life expectancy at birth on six maps, 1960 to 2050", "6",
    [1960, 1975, 1990, 2005, 2023, 2050].map((year) => map("life_expectancy", { year }))),
  make("Ageing: two pyramids", ["people"], "Japan and Niger's population pyramids in 2023, each against 1975", "2h", [
    { view: "pyramid", year: 2023, links: { ...DEFAULT_LINKS, year: true } },
    { view: "pyramid", year: 2023, pyr: "1975", links: { ...DEFAULT_LINKS, year: true } },
  ], ["JPN", "NER"]),
  make("Wealth and health (bubbles)", ["people"], "Income per person against life expectancy, bubbles sized by people and coloured by continent", "1",
    [{ view: "scatter", indicator: "gdp_ppp_per_capita", xy: "life_expectancy,pop_total,xm,continent" }], ["CHN", "IND", "USA"]),
  make("Rich and old (bubbles)", ["people"], "Income against median age, beside a map of the share aged 65 and over", "2h", [
    { view: "scatter", indicator: "gdp_ppp_per_capita", xy: "median_age,pop_total,xm,continent" },
    map("pop_share_65_plus"),
  ], ["JPN", "NGA", "USA"]),
  make("Migration and ageing", ["people"], "Net migration and median age on two maps, and one against the other", "3", [
    map("net_migration_rate"), map("median_age"),
    { view: "scatter", indicator: "median_age", xy: "net_migration_rate,pop_total,,continent" },
  ]),
  make("Migration in and out", ["people", "nz"], "People born abroad living in each country, and each country's people living abroad, with New Zealand's lines", "3", [
    map("migrant_stock"), map("emigrant_stock"), chart("migrant_stock", { cols: ["emigrant_stock"] }),
  ], ["NZL"]),
  make("Refugees", ["people"], "Refugees each country hosts, and refugees from each country with this year's fighting and unrest on top", "2h", [
    map("refugees_hosted"), map("refugees_from", { layerIds: ["conflict_events"], hexIds: ["conflict_events"] }),
  ], [], { win: "1y" }),
  make("Schooling to 2100", ["people"], "Average years of schooling in 2020 and 2060, and the path to 2100", "3", [
    map("wic_mys", { year: 2020 }), map("wic_mys", { year: 2060 }), chart("wic_mys", { range: "1950-2100" }),
  ], ["NZL", "IND", "NGA"]),
  make("Voter turnout", ["people"], "Turnout at parliamentary elections, and fifty years of it for NZ, the UK and Australia", "2h", [
    map("turnout_parliamentary"), chart("turnout_parliamentary", { range: "h50f0" }),
  ], ["NZL", "GBR", "AUS"]),
  make("Where people live (spikes)", ["people"], "People in each square as a mountain map over Asia, with towns of 15,000 and more, in Deep Water", "1",
    [plain({ layerIds: ["pop_grid", "towns"], sp: L("pop_grid"), ms: "deep" })], [], { at: "100,25,2.4" }),
  make("Cities: size and stress", ["people"], "City outlines, our City stress score and every town counted in hexagons", "1",
    [plain({ layerIds: ["urban_centres", "city_stress", "towns"], hexIds: ["towns"] })], [], { at: "20,35,2" }),

  // ---- Economy and money
  make("Country focus: NZ and Australia", ["economy", "nz"], "Income per person on a map of Oceania, its lines, and a table with growth and life expectancy", "3", [
    map("gdp_ppp_per_capita", { links: own }), chart("gdp_ppp_per_capita"),
    { view: "table", indicator: "gdp_ppp_per_capita", cols: [CHANGE_COL, "gdp_growth", "life_expectancy"] },
  ], ["NZL", "AUS"], { at: "150,-25,2.6" }),
  make("Growth and inflation, three crises", ["economy"], "GDP growth and inflation in the Asian crisis, the financial crisis and the pandemic", "6", [
    ...[1998, 2009, 2020].map((year) => map("gdp_growth", { year })),
    ...[1998, 2009, 2022].map((year) => map("inflation", { year })),
  ]),
  make("New Zealand by governing party", ["economy", "nz"], "Growth, jobs, prices and migration since 1975, shaded by the party in government", "4",
    ["gdp_growth", "unemployment", "inflation", "net_migration_rate"].map((indicator) => chart(indicator, { xy: ",,g", range: "h50f0" })), ["NZL"]),
  make("UK by governing party", ["economy"], "The UK's growth, jobs, prices and migration since 1975, shaded by the party in government", "4",
    ["gdp_growth", "unemployment", "inflation", "net_migration_rate"].map((indicator) => chart(indicator, { xy: ",,g", range: "h50f0" })), ["GBR"]),
  make("Debt and credit", ["economy"], "Government debt now, private credit over fifty years, and government debt since 1800", "3", [
    map("central_govt_debt_gdp"),
    chart("private_credit_gdp", { cols: ["central_govt_debt_gdp"], range: "h50f0" }),
    chart("govt_debt_gdp_long"),
  ], ["USA", "JPN", "GBR"]),
  make("Price levels and income", ["economy"], "How dear each country is against what people earn", "2h", [
    map("price_level_ratio"),
    { view: "scatter", indicator: "gdp_ppp_per_capita", xy: "price_level_ratio,pop_total,xm,continent" },
  ], ["NZL", "CHE", "IND"]),
  make("House prices and debt", ["economy"], "House prices against incomes, real house prices and household debt in the four key countries", "3", [
    map("oecd_price_to_income_vs_avg"), chart("bis_house_price_real", { range: "h50f0" }), chart("bis_household_credit_gdp", { range: "h50f0" }),
  ], ["NZL", "AUS", "GBR", "USA"]),
  make("G20 economies by size (ranks)", ["economy"], "How the G20 economies and the top 15 by income per person have moved up and down", "2h", [
    { view: "ranks", indicator: "gdp_usd", rk: "1980:10,g:g20,,0" },
    { view: "ranks", indicator: "gdp_ppp_per_capita", rk: "1990:5,a,,15" },
  ], ["NZL", "AUS", "CHN", "IND"]),
  make("Growth bands and the world's people", ["economy"], "Countries in bands of growth, and the world's people as a circle of shares", "2h", [
    { view: "bands", indicator: "gdp_growth" }, { view: "shares", indicator: "pop_total" },
  ], ["NZL"]),
  make("Four key countries side by side", ["economy", "nz"], "New Zealand, Australia, the UK and the US: growth, jobs, prices and real house prices", "4",
    ["gdp_growth", "unemployment", "inflation", "bis_house_price_real"].map((indicator) => chart(indicator, { range: "h25f5" })), ["NZL", "AUS", "GBR", "USA"]),
  make("A sector's trade routes", ["economy", "trade"], "Each country's share of the world's dairy exports with the 30 biggest routes; pick any sector in the indicator list", "1",
    [map("sec__s_dairy__x__world", { layerIds: ["sector_routes"] })], ["NZL"]),

  // ---- Energy, mines and industry
  make("Energy transition", ["energy"], "Renewables' share of electricity with each place's electricity mix as pies, coal against renewables, and CO2 against income", "3", [
    map("renewables_share_elec", { layerIds: ["electricity_mix"] }),
    chart("renewables_share_elec", { cols: ["coal_share_elec"] }),
    { view: "scatter", indicator: "gdp_ppp_per_capita", xy: "co2_per_capita,pop_total,xm,continent" },
  ], ["DEU", "GBR", "CHN"]),
  make("Power grid", ["energy"], "Power plants (in hexagons zoomed out), power lines and electricity traded between countries, over Europe", "1",
    [plain({ layerIds: ["power_plants", "power_lines", "power_links"], hexIds: ["power_plants"] })], [], { at: "12,50,3.6" }),
  make("Oil from field to refinery", ["energy"], "Big oil and gas fields, oil pipelines, refineries, LNG terminals and the shipping lanes between, in Deep Water", "1",
    [plain({ layerIds: ["big_fields", "oil_pipelines", "refineries", "lng_terminals", "shipping_lanes"], ms: "deep" })], [], { at: "50,28,2.2" }),
  make("Gas and LNG", ["energy"], "Gas fields, gas pipelines, LNG terminals and the chokepoints the tankers pass", "1",
    [plain({ layerIds: ["big_fields", "gas_pipelines", "lng_terminals", "chokepoints"] })], [], { at: "35,45,2.6" }),
  make("Mines by metal", ["energy"], "Big mines coloured by metal, their outlines and the mines seen from space, over the Andes", "1",
    [plain({ layerIds: ["big_mines", "mine_outlines", "mines"] })], [], { at: "-70,-22,4" }),
  make("Steel and cement", ["energy"], "Steel plants by how they make steel, cement plants and their grounds, over China", "1",
    [plain({ layerIds: ["steel_plants", "cement_plants", "industry_sites"] })], [], { at: "115,33,3.8" }),
  make("Fields and farms", ["energy", "nz"], "Crops and animals, land use from the map and your watched fields over the Waikato, on satellite", "1",
    [plain({ layerIds: ["farm_areas", "map_landuse", "watched_fields"], bg: "satellite" })], [], { at: "175.4,-37.9,7.5" }),

  // ---- Trade, shipping and transport
  make("Chokepoints", ["trade"], "The world's straits and canals with ships now (in hexagons), the lanes, Arctic routes and ports against normal, in Deep Water", "1",
    [plain({ layerIds: ["chokepoints", "shipping_lanes", "arctic_routes", "live_ships", "port_pressure"], hexIds: ["live_ships"], ms: "deep" })], [],
    { at: "60,22,1.8" }, ["AISSTREAM_API_KEY"]),
  make("Pacific", ["trade", "nz"], "The Pacific's lanes, chokepoints, undersea cables and sea borders over the sea floor, Pacific Islands selected, in Deep Water", "1",
    [plain({ layerIds: ["shipping_lanes", "chokepoints", "cables", "eez_lines", "sea_floor", "undersea_features"], ms: "deep" })],
    ["FJI", "PNG", "WSM", "TON"], { at: "185,-12,2" }),
  make("High North", ["trade", "hazards"], "The Arctic in Deep Water: this year's sea ice, the Arctic sea routes, shipping lanes and chokepoints", "1",
    [plain({ layerIds: ["sea_ice", "arctic_routes", "chokepoints", "shipping_lanes"], ms: "deep" })], [], { at: "100,74,1.9" }),
  make("Ports now vs normal", ["trade"], "Ship calls against each port's normal over the last 90 days, the ports and the chokepoints", "1",
    [plain({ layerIds: ["port_pressure", "ports", "chokepoints"] })], [], { at: "60,15,1.6", win: "90d" }),
  make("Ships now on the sea lanes", ["trade", "live"], "Ships now counted in hexagons along the shipping lanes and chokepoints, in Deep Water", "1",
    [plain({ layerIds: ["live_ships", "shipping_lanes", "chokepoints"], hexIds: ["live_ships"], ms: "deep" })], [],
    { at: "105,10,2.6" }, ["AISSTREAM_API_KEY"]),
  make("Planes and routes flown", ["trade"], "Routes flown last week, airports and planes in the air now", "1",
    [plain({ layerIds: ["routes_flown", "airports", "live_planes"] })], [], { at: "150,-30,3" }, ["OPENSKY_CLIENT_ID"]),
  make("Rail, roads and ferries", ["trade"], "Railways, main roads, ferry routes and Australia's freight trains", "1",
    [plain({ layerIds: ["railways", "ne_roads", "ne_ferries", "rail_freight"] })], [], { at: "145,-33,4" }),
  make("Cables and data centres", ["trade"], "Undersea internet cables, where they land and the data centres beside them, in Signal", "1",
    [plain({ layerIds: ["cables", "cable_landings", "datacentres"], ms: "signal" })], [], { at: "120,10,1.8" }),
  make("Sea borders and airspace", ["trade", "nz"], "Each country's economic zone at sea beside the airspace its air traffic control covers", "2h", [
    plain({ layerIds: ["eez_lines"] }), plain({ layerIds: ["airspace"] }),
  ], [], { at: "170,-25,2.6" }),

  // ---- Conflict, security and alliances
  make("Military spending", ["conflict"], "Military spending as a share of GDP, with military bases; fifty years of it and a table", "3", [
    map("military_spending_gdp", { layerIds: ["military_bases"] }),
    chart("military_spending_gdp", { range: "h50f0" }),
    { view: "table", indicator: "military_spending_gdp", cols: [CHANGE_COL, "gdp_ppp_per_capita"] },
  ], ["USA", "CHN", "RUS"]),
  make("Conflict watch", ["conflict"], "CrisisWatch, events, news on your watch words, fighting and unrest (in hexagons) and the front line, last 30 days", "1",
    [plain({ layerIds: ["crisiswatch", "events", "news", "conflict_events", "front_line"], hexIds: ["conflict_events"] })], [], { at: "30,25,1.6", win: "30d" }),
  make("Ukraine front", ["conflict"], "The front line, fighting this month, military planes now and GPS interference", "1",
    [plain({ layerIds: ["front_line", "conflict_events", "live_military", "gps_jamming"] })], [], { at: "35,48.5,5.2", win: "30d" }),
  make("Middle East watch", ["conflict"], "Fighting, military bases, military planes now and the Gulf's chokepoints, in Deep Water", "1",
    [plain({ layerIds: ["conflict_events", "military_bases", "live_military", "chokepoints"], ms: "deep" })], [], { at: "45,28,3.6", win: "30d" }),
  make("Alliances today", ["conflict"], "NATO, the CSTO, the SCO and AUKUS on today's map, in Signal", "1",
    [plain({ layerIds: ["alliances"], ms: "signal" })], [], { at: "40,40,1.6", mo: "", bl: "nato,csto,sco,aukus" }),
  make("GPS jamming and military planes", ["conflict"], "Where planes report poor GPS today, with military planes in the air, Baltic to Black Sea", "1",
    [plain({ layerIds: ["gps_jamming", "live_military"] })], [], { at: "28,52,3.8" }),
  make("Travel advice and stress", ["conflict"], "Travel advisories beside our Stress now score", "2h", [
    plain({ layerIds: ["advisories"] }), plain({ layerIds: ["stress_now"] }),
  ]),

  // ---- Hazards, weather and climate
  make("Hazards", ["hazards"], "Earthquakes (in hexagons when crowded), volcanoes, plate boundaries, faults and storms now, round the Pacific", "1",
    [plain({ layerIds: ["earthquakes", "volcanoes", "plate_boundaries", "active_faults", "storms_active"] })], [], { at: "170,0,1.6", win: "1y" }),
  make("Weather this week", ["hazards", "nz"], "Four linked maps of New Zealand: temperature, rain, wind and pressure for the hour on the weather bar", "4",
    (["wx_temp", "wx_rain", "wx_wind", "wx_pressure"] as LayerId[]).map((id) => plain({ layerIds: [id] })), [], { at: NZ }),
  make("Storms and warnings", ["hazards"], "Storms now and their past tracks, official weather warnings and rain radar", "1",
    [plain({ layerIds: ["storms_active", "storm_tracks", "weather_warnings", "wx_radar"] })], [], { at: "150,-20,2.6", win: "1y" }),
  make("Fires and smoke", ["hazards"], "Wildfires in the last day and week with smoke and haze, on satellite", "1",
    [plain({ layerIds: ["fires_now", "fires_week", "smoke"], bg: "satellite" })], [], { at: WORLD }),
  make("Heat on land and sea", ["hazards"], "Heatwaves in big cities, marine heatwaves and coral bleaching", "1",
    [plain({ layerIds: ["heat_now", "marine_heat", "coral_alerts"] })], [], { at: WORLD }),
  make("Ice and sea level", ["hazards"], "Sea ice this month, glaciers and ice shelves, and how fast the sea is rising at each tide gauge", "1",
    [plain({ layerIds: ["sea_ice", "ne_ice", "tide_gauges"] })], [], { at: "0,-60,1.4" }),

  // ---- Live now
  make("Live wall: Auckland", ["live", "nz"], "Four maps, each its own place: ships in the Hauraki Gulf, planes over New Zealand, Auckland's trains and cameras", "4", [
    plain({ layerIds: ["live_ships"], links: own }), plain({ layerIds: ["live_planes"], links: own }),
    plain({ layerIds: ["live_trains"], links: own }), plain({ layerIds: ["live_cameras"], links: own }),
  ], [], { at: `175.1,-36.7,9;${NZ};174.77,-36.87,11;${AKL}` }, ["AISSTREAM_API_KEY", "OPENSKY_CLIENT_ID", "AT_API_KEY"]),
  make("Planes and ships at night", ["live"], "Planes and ships now (in hexagons) over night lights, with where it is night now", "1",
    [plain({ layerIds: ["live_planes", "live_ships", "night"], hexIds: ["live_planes", "live_ships"], bg: "night" })], [],
    { at: "120,0,1.8" }, ["AISSTREAM_API_KEY", "OPENSKY_CLIENT_ID"]),
  make("Satellites overhead", ["live"], "Satellites where they are now and where it is night, in Signal", "1",
    [plain({ layerIds: ["satellites", "night"], ms: "signal" })], [], { at: WORLD }),
  make("Out and about", ["live", "nz"], "Wildlife people saw lately, street photos and cameras round Auckland", "1",
    [plain({ layerIds: ["wildlife", "street_photos", "live_cameras"] })], [], { at: "174.76,-36.86,11" }),

  // ---- Satellite and close-up
  make("Big events now", ["satellite", "hazards"], "The big events being followed, earthquakes and disasters of the last 30 days", "1",
    [plain({ layerIds: ["big_events", "earthquakes", "disaster_events"] })], [], { at: WORLD, win: "30d" }),
  make("New Maxar pictures", ["satellite"], "Where Maxar has released very sharp disaster pictures (new ones bright) and the disasters, on satellite", "1",
    [plain({ layerIds: ["maxar_pictures", "disaster_events"], bg: "satellite" })], [], { at: WORLD }),
  make("My zones", ["satellite", "nz"], "Your watched zones coloured by their last check, on sharp aerial photos", "1",
    [plain({ layerIds: ["my_zones"], bg: "sharp" })], [], { at: NZ }),
  make("Land and water change", ["satellite", "nz"], "Land change worked out here, water gained and lost since 1984 and New Zealand's land cover change", "1",
    [plain({ layerIds: ["land_change", "water_change", "nz_land_change"] })], [], { at: "175,-40,5" }),
  make("Dark ships and oil slicks", ["satellite"], "Radar ship spots, ships gone silent, possible oil slicks and ships now, South-East Asia", "1",
    [plain({ layerIds: ["radar_ships", "went_dark", "oil_slicks", "live_ships"] })], [], { at: "110,5,3.6" }, ["GFW_API_TOKEN", "AISSTREAM_API_KEY"]),
  make("Flares, mines, solar and wind from space", ["satellite", "energy"], "Gas flares, mines, solar farms and wind turbines seen from space, over night lights", "1",
    [plain({ layerIds: ["gas_flares", "mines", "renewables"], bg: "night" })], [], { at: "48,28,4" }),
  make("Forest loss", ["satellite"], "Forest alerts, tree cover lost each year and tree height, over the Amazon", "1",
    [plain({ layerIds: ["forest_alerts", "tree_loss", "tree_height"] })], [], { at: "-60,-8,4.2" }),

  // ---- History and places
  make("Cold War 1985", ["history", "conflict"], "NATO filled and the Warsaw Pact outlined on the borders of July 1985, in Signal", "1",
    [plain({ layerIds: ["alliances", "borders_then"], ms: "signal" })], [], { at: "40,50,1.7", mo: "1985-07", bl: "nato,warsaw-pact" }),
  make("Europe in July 1914", ["history"], "Europe's states and borders on the eve of the First World War, with events and castles of the time", "1",
    [plain({ layerIds: ["history_world", "borders_then"], ms: "signal" })], [], { at: "15,48,3.4", hy: 1914, mo: "1914-07" }),
  make("Empires in 1500", ["history"], "The world's states and empires in 1500, with events within 25 years", "1",
    [plain({ layerIds: ["history_world"] })], [], { at: "60,30,1.6", hy: 1500 }),
  make("Castles and heritage", ["history"], "Castles, forts, palaces and pā, their outlines, World Heritage sites and the most visited places", "1",
    [plain({ layerIds: ["historic_places", "historic_outlines", "heritage_sites", "visited_sites"] })], [], { at: "10,48,4" }),
  make("Disputed areas and claims", ["history"], "Disputed areas, Antarctic claims and research stations, and parts of countries", "1",
    [plain({ layerIds: ["ne_disputed", "antarctic_claims", "antarctic_stations", "ne_subunits"] })], [], { at: "60,10,1.4" }),
  make("Names on the map", ["history"], "Mountain ranges, deserts, seas, straits and peaks, named over shaded relief", "1",
    [plain({ layerIds: ["ne_land_names", "ne_sea_names", "ne_peaks"], bg: "relief" })], [], { at: "80,35,2.6" }),

  // ---- New Zealand (most are above too)
  make("NZ close up", ["nz"], "New Zealand's sea borders, rivers, GeoNet earthquakes and weather warnings over shaded relief", "1",
    [plain({ layerIds: ["eez_lines", "rivers", "earthquakes", "weather_warnings"], bg: "relief" })], [], { at: NZ, win: "90d" }),
  make("NZ land", ["nz"], "Land cover change, crops and animals and street trees, on sharp aerial photos", "1",
    [plain({ layerIds: ["nz_land_change", "farm_areas", "street_trees"], bg: "sharp" })], [], { at: "174.8,-37.3,7" }),
];

// The layers a starter turns on (for its "needs" tag), by letter.
export function starterLetters(query: string): string {
  const p = new URLSearchParams(query).get("p") ?? "";
  return [...new Set(p.split("~").flatMap((t) => [...(t.split(".")[10] ?? "")]))].join("");
}

