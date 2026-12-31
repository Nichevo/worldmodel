// The starter layouts in the map page's Layouts menu, in groups (one layout can sit in two; it is kept once).
// Each is an ordinary layout address (as a saved layout), built from the same parts as the URL, plus:
//   at=lng,lat,zoom where the first map looks, or one per map separated by ";" (maps that follow the first leave theirs empty)
//   mo=YYYY-MM the map's month, bl=nato,csto the groups the Alliances and blocs layer shows, hy=1500 the World in year layer's year
// Layers are named by id, so the type checker stops a layout naming a layer that no longer exists; the API's tests check
// that every indicator named here is still made by a source (app/api/tests/test_starters.py).

import {
  CHANGE_COL, DEFAULT, DEFAULT_LINKS, MAP_LAYERS, NO_INDICATOR, panel, toQuery,
  type Layout, type LayerId, type LiveTab, type Panel,
} from "@/lib/workspace";
import { CARTO_DEFAULT, cartoToken } from "@/lib/cartogram";

export type StarterGroup = "people" | "economy" | "energy" | "trade" | "wars" | "military" | "hazards" | "live" | "satellite" | "history" | "nz";
export const STARTER_GROUPS: { id: StarterGroup; label: string }[] = [
  { id: "people", label: "People and society" },
  { id: "economy", label: "Economy and money" },
  { id: "energy", label: "Energy, mines and industry" },
  { id: "trade", label: "Trade, shipping and transport" },
  { id: "wars", label: "Wars and fighting" },
  { id: "military", label: "Military, security and alliances" },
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
type Extra = { at?: string; mo?: string; bl?: string; hy?: number; win?: string; split?: [number, number] };
const DESC: Record<string, string> = { deep: "Deep Water", signal: "Signal", satellite: "satellite", sharp: "sharp aerial", night: "night lights", relief: "relief", landcover: "land cover" };

function make(name: string, groups: StarterGroup[], hint: string, layout: Layout, panels: P[], selection: string[] = [],
  extra: Extra = {}, keys?: string[]): Starter {
  const ps = panels.map(({ layerIds, hexIds, ...p }, i) => panel(`p${i}`, {
    ...p, ...(layerIds ? { layers: L(...layerIds) } : {}), ...(hexIds ? { hx: L(...hexIds) } : {}) }));
  let query = toQuery({ ...DEFAULT, layout, panels: ps, selection, win: extra.win ?? "", split: extra.split ?? DEFAULT.split });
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
// A table beside a map: the places in the map's view (any layer PlacesTable lists), or a Ships and planes table.
const places = (layer: string): P => ({ view: "places", lv: layer });
const live = (tab: LiveTab): P => ({ view: "live", lv: tab });
const table = (indicator: string, cols: string[] = []): P => ({ view: "table", indicator, cols: [CHANGE_COL, ...cols] });
const WIDE_MAP: [number, number] = [0.6, 0.5]; // map and table side by side, the map wider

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
  make("World population and median age", ["people"], "A bubble per country sized by its people and filled to its median age, 1950 to the UN's 2100; play or drag the year", "1",
    [map("pop_total", { layerIds: ["cartogram"], cg: cartoToken({ ...CARTO_DEFAULT, under: "p", fill: "median_age" }) })], ["CHN", "IND", "NGA"]),
  make("Migration and ageing", ["people"], "Net migration and median age on two maps, and one against the other", "3", [
    map("net_migration_rate"), map("median_age"),
    { view: "scatter", indicator: "median_age", xy: "net_migration_rate,pop_total,,continent" },
  ]),
  make("Migration in and out", ["people", "nz"], "People born abroad living in each country, and each country's people living abroad, with New Zealand's lines", "3", [
    map("migrant_stock"), map("emigrant_stock"), chart("migrant_stock", { cols: ["emigrant_stock"] }),
  ], ["NZL"]),
  make("Refugees and the displaced", ["people", "wars"], "Refugees each country hosts, refugees from each country with this year's fighting on top, and people displaced inside their own country", "3", [
    map("refugees_hosted"), map("refugees_from", { layerIds: ["conflict_events"], hexIds: ["conflict_events"] }), map("idps"),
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
  make("Money sent home", ["economy"], "Money migrants send home as a share of GDP, and a table with how many of each country's people live abroad", "2h", [
    map("remittances_received_gdp"), table("remittances_received_gdp", ["emigrant_stock"]),
  ], ["NZL", "WSM", "TON"], { split: WIDE_MAP }),
  make("Exchange rates", ["economy", "nz"], "The New Zealand and Australian dollar and the pound against the US dollar over 25 years, beside inflation on a map", "2h", [
    chart("exchange_rate_usd", { range: "h25f0" }), map("inflation"),
  ], ["NZL", "AUS", "GBR"]),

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
  make("Power plants: map and list", ["energy"], "Power plants by fuel over Australia, beside a table of the plants in view (size, fuel, year built); move the map and the list follows", "2h", [
    plain({ layerIds: ["power_plants"] }), places("power_plants"),
  ], [], { at: "134,-27,3.4", split: WIDE_MAP }),
  make("Mines: map and list", ["energy"], "Big mines by metal over Western Australia, beside a table of the mines in view", "2h", [
    plain({ layerIds: ["big_mines", "mine_outlines"] }), places("big_mines"),
  ], [], { at: "120,-25,4.4", split: WIDE_MAP }),
  make("Refineries and crude", ["energy"], "Oil refineries, oil pipelines and shipping lanes over Asia, beside a table of the refineries in view by size", "2h", [
    plain({ layerIds: ["refineries", "oil_pipelines", "shipping_lanes"] }), places("refineries"),
  ], [], { at: "100,20,2.6", split: WIDE_MAP }),
  make("Nuclear power", ["energy"], "Nuclear's share of electricity on a map, and nuclear against coal for France, Japan and Germany", "2h", [
    map("nuclear_share_elec"), chart("nuclear_share_elec", { cols: ["coal_share_elec"] }),
  ], ["FRA", "JPN", "DEU"]),
  make("Coal's long goodbye", ["energy"], "Coal's share of electricity with power plants on the map, and since 1985 for China, India and the US", "2h", [
    map("coal_share_elec", { layerIds: ["power_plants"] }), chart("coal_share_elec", { range: "1985-2025" }),
  ], ["CHN", "IND", "USA"]),

  // ---- Trade, shipping and transport (the shipping ones are a map with a table of what is in its view)
  make("Chokepoints", ["trade"], "The world's straits and canals with ships now (in hexagons), the lanes, Arctic routes and ports against normal, in Deep Water, beside a table of the chokepoints in view", "2h", [
    plain({ layerIds: ["chokepoints", "shipping_lanes", "arctic_routes", "live_ships", "port_pressure"], hexIds: ["live_ships"], ms: "deep" }),
    places("chokepoints"),
  ], [], { at: "60,22,1.8", split: WIDE_MAP }, ["AISSTREAM_API_KEY"]),
  make("Pacific", ["trade", "nz"], "The Pacific's lanes, chokepoints, undersea cables and sea borders over the sea floor, Pacific Islands selected, in Deep Water", "1",
    [plain({ layerIds: ["shipping_lanes", "chokepoints", "cables", "eez_lines", "sea_floor", "undersea_features"], ms: "deep" })],
    ["FJI", "PNG", "WSM", "TON"], { at: "185,-12,2" }),
  make("High North", ["trade", "hazards"], "The Arctic in Deep Water: this year's sea ice, the Arctic sea routes, shipping lanes and chokepoints", "1",
    [plain({ layerIds: ["sea_ice", "arctic_routes", "chokepoints", "shipping_lanes"], ms: "deep" })], [], { at: "100,74,1.9" }),
  make("Ports now vs normal", ["trade"], "Ship calls against each port's normal over the last 90 days, the ports and the chokepoints, beside the ports table (calls, time in port)", "2h", [
    plain({ layerIds: ["port_pressure", "ports", "chokepoints"] }), live("ports"),
  ], [], { at: "60,15,1.6", win: "90d", split: WIDE_MAP }),
  make("Ships now on the sea lanes", ["trade", "live"], "Ships now counted in hexagons along the shipping lanes and chokepoints, in Deep Water, beside the ship counts by type and area", "2h", [
    plain({ layerIds: ["live_ships", "shipping_lanes", "chokepoints"], hexIds: ["live_ships"], ms: "deep" }), live("ship-counts"),
  ], [], { at: "105,10,2.6", split: WIDE_MAP }, ["AISSTREAM_API_KEY"]),
  make("Planes and routes flown", ["trade"], "Routes flown last week, airports and planes in the air now, beside a table of the airports in view", "2h", [
    plain({ layerIds: ["routes_flown", "airports", "live_planes"] }), places("airports"),
  ], [], { at: "150,-30,3", split: WIDE_MAP }, ["OPENSKY_CLIENT_ID"]),
  make("Rail, roads and ferries", ["trade"], "Railways, main roads, ferry routes and Australia's freight trains", "1",
    [plain({ layerIds: ["railways", "ne_roads", "ne_ferries", "rail_freight"] })], [], { at: "145,-33,4" }),
  make("Cables and data centres", ["trade"], "Undersea internet cables, where they land and the data centres beside them, in Signal, beside a table of the landing points in view", "2h", [
    plain({ layerIds: ["cables", "cable_landings", "datacentres"], ms: "signal" }), places("cable_landings"),
  ], [], { at: "120,10,1.8", split: WIDE_MAP }),
  make("Sea borders and airspace", ["trade", "nz"], "Each country's economic zone at sea beside the airspace its air traffic control covers", "2h", [
    plain({ layerIds: ["eez_lines"] }), plain({ layerIds: ["airspace"] }),
  ], [], { at: "170,-25,2.6" }),
  make("Busiest ports: map and list", ["trade"], "Ports sized by ship calls over East and South-East Asia, beside a table of the ports in view, biggest first", "2h", [
    plain({ layerIds: ["ports", "shipping_lanes"] }), places("ports"),
  ], [], { at: "112,18,3", split: WIDE_MAP }),
  make("Liner services", ["trade"], "Ports and lanes over East Asia, beside the liner services (loops of ports) worked out from ships' port calls", "2h", [
    plain({ layerIds: ["ports", "shipping_lanes"] }), live("services"),
  ], [], { at: "125,28,3", split: WIDE_MAP }),
  make("NZ ships due", ["trade", "nz"], "New Zealand's ports and ships now, beside the ships due from the ports' published schedules", "2h", [
    plain({ layerIds: ["ports", "live_ships"] }), live("schedules"),
  ], [], { at: NZ, split: WIDE_MAP }, ["AISSTREAM_API_KEY"]),
  make("Who trades most", ["trade"], "Trade as a share of GDP on a map, beside a table with exports, imports and the average tariff", "2h", [
    map("trade_share_gdp"), table("trade_share_gdp", ["exports_share_gdp", "imports_share_gdp", "tariff_rate_weighted"]),
  ], ["NZL", "AUS", "GBR", "USA"], { split: WIDE_MAP }),
  make("Export concentration", ["trade"], "How much each country's exports rest on a few products (0 spread, 1 one product), beside a table with exports and trade as shares of GDP", "2h", [
    map("export_product_hhi"), table("export_product_hhi", ["exports_share_gdp", "trade_share_gdp"]),
  ], ["NZL", "AUS", "CHL"], { split: WIDE_MAP }),
  make("Tourism", ["trade"], "Tourist arrivals on a map, beside a table with tourism's share of exports and what people spend abroad", "2h", [
    map("tourist_arrivals_un"), table("tourist_arrivals_un", ["tourism_share_exports", "tourism_spending_abroad_usd"]),
  ], ["NZL", "FJI", "THA"], { split: WIDE_MAP }),
  make("A sector's trade routes", ["economy", "trade"], "Each country's share of the world's dairy exports with the 30 biggest routes; pick any sector in the indicator list", "1",
    [map("sec__s_dairy__x__world", { layerIds: ["sector_routes"] })], ["NZL"]),

  // ---- Wars and fighting
  make("Conflict watch", ["wars"], "CrisisWatch, events, news on your watch words, fighting and unrest (in hexagons) and the front line, last 30 days", "1",
    [plain({ layerIds: ["crisiswatch", "events", "news", "conflict_events", "front_line"], hexIds: ["conflict_events"] })], [], { at: "30,25,1.6", win: "30d" }),
  make("Ukraine front", ["wars"], "The front line, fighting this month, military planes now and GPS interference", "1",
    [plain({ layerIds: ["front_line", "conflict_events", "live_military", "gps_jamming"] })], [], { at: "35,48.5,5.2", win: "30d" }),
  make("Middle East watch", ["wars"], "Fighting, military bases, military planes now and the Gulf's chokepoints, in Deep Water", "1",
    [plain({ layerIds: ["conflict_events", "military_bases", "live_military", "chokepoints"], ms: "deep" })], [], { at: "45,28,3.6", win: "30d" }),
  make("Fighting this year: map and list", ["wars"], "Fighting and unrest over the last 12 months (in hexagons when crowded), beside a table of the events in view: deaths, kind, place", "2h", [
    plain({ layerIds: ["conflict_events"], hexIds: ["conflict_events"] }), places("conflict_events"),
  ], [], { at: "30,15,1.6", win: "1y", split: WIDE_MAP }),
  make("Deaths in fighting", ["wars"], "Deaths in fighting per country on a map, the last 30 years for five of the worst, and a table with refugees from each and people displaced", "3", [
    map("fighting_deaths"), chart("fighting_deaths", { range: "h30f0" }), table("fighting_deaths", ["refugees_from", "idps"]),
  ], ["UKR", "SDN", "MMR", "COD", "ETH"]),
  make("Sudan and the Sahel", ["wars"], "Fighting and unrest from Sudan to Mali with CrisisWatch ratings, beside the refugees each country hosts", "2h", [
    plain({ layerIds: ["conflict_events", "crisiswatch"] }), map("refugees_hosted"),
  ], ["SDN", "TCD", "MLI", "BFA", "NER"], { at: "12,14,3.4", win: "1y" }),
  make("Myanmar", ["wars"], "Fighting and unrest across Myanmar, beside people displaced inside each country and the refugees its neighbours host", "3", [
    plain({ layerIds: ["conflict_events"] }), map("idps"), map("refugees_hosted"),
  ], ["MMR", "BGD", "THA"], { at: "96,20,4.6", win: "1y" }),
  make("Eastern Congo and the Great Lakes", ["wars"], "Fighting round Goma and Bunia with big mines by metal (the minerals armed groups fight over) and CrisisWatch", "1",
    [plain({ layerIds: ["conflict_events", "big_mines", "crisiswatch"] })], ["COD", "RWA", "UGA", "BDI"], { at: "28.5,-1.5,6", win: "1y" }),
  make("Red Sea and Bab el-Mandeb", ["wars", "trade"], "Fighting in Yemen, the strait, ships now, ships gone silent and the shipping lanes, in Deep Water", "1",
    [plain({ layerIds: ["conflict_events", "chokepoints", "live_ships", "went_dark", "shipping_lanes"], ms: "deep" })], [],
    { at: "42,15,5", win: "90d" }, ["AISSTREAM_API_KEY"]),
  make("Taiwan Strait", ["wars"], "Military bases, military planes and ships now, the strait and sea borders", "1",
    [plain({ layerIds: ["military_bases", "live_military", "live_ships", "chokepoints", "eez_lines"] })], [], { at: "120,24,5.6" }, ["AISSTREAM_API_KEY"]),
  make("Korean peninsula", ["wars"], "Military bases, military planes now, GPS interference and sea borders round the Koreas and Japan", "1",
    [plain({ layerIds: ["military_bases", "live_military", "gps_jamming", "eez_lines"] })], [], { at: "129,37.5,5.2" }),
  make("Protests and riots", ["wars"], "Protests this year on a map with fighting and unrest on top, beside a table of protests and riots by country", "2h", [
    map("acled_protests", { layerIds: ["conflict_events"] }), table("acled_protests", ["acled_riots"]),
  ], [], { win: "1y", split: WIDE_MAP }),
  make("Internet shutdowns", ["wars"], "Hours of internet outage per country with fighting and unrest on top, beside a table of the worst", "2h", [
    map("internet_outage_hours", { layerIds: ["conflict_events"] }), table("internet_outage_hours"),
  ], [], { win: "1y", split: WIDE_MAP }),

  // ---- Military, security and alliances
  make("Military spending", ["military"], "Military spending as a share of GDP, with military bases; fifty years of it and a table", "3", [
    map("military_spending_gdp", { layerIds: ["military_bases"] }),
    chart("military_spending_gdp", { range: "h50f0" }),
    { view: "table", indicator: "military_spending_gdp", cols: [CHANGE_COL, "gdp_ppp_per_capita"] },
  ], ["USA", "CHN", "RUS"]),
  make("Alliances today", ["military"], "NATO, the CSTO, the SCO and AUKUS on today's map, in Signal", "1",
    [plain({ layerIds: ["alliances"], ms: "signal" })], [], { at: "40,40,1.6", mo: "", bl: "nato,csto,sco,aukus" }),
  make("GPS jamming and military planes", ["military"], "Where planes report poor GPS today, with military planes in the air, Baltic to Black Sea", "1",
    [plain({ layerIds: ["gps_jamming", "live_military"] })], [], { at: "28,52,3.8" }),
  make("Travel advice and stress", ["military"], "Travel advisories beside our Stress now score", "2h", [
    plain({ layerIds: ["advisories"] }), plain({ layerIds: ["stress_now"] }),
  ]),
  make("Military strength (Global Firepower)", ["military"], "Global Firepower's PowerIndex (its own blended score; lower is stronger), beside a table with active troops, nuclear warheads and budget", "2h", [
    map("gfp_power_index"), table("gfp_power_index", ["gfp_personnel_active", "nuclear_warheads", "gfp_budget_usd"]),
  ], ["USA", "CHN", "RUS", "IND"]),
  make("Nuclear weapons", ["military"], "Nuclear warheads per country with military bases on the map, and since 1945 for the five biggest", "2h", [
    map("nuclear_warheads", { layerIds: ["military_bases"] }), chart("nuclear_warheads", { range: "1945-2025" }),
  ], ["USA", "RUS", "CHN", "FRA", "GBR"]),
  make("Arms trade", ["military"], "Arms exports and arms imports on two maps, and a table of both", "3", [
    map("arms_exports"), map("arms_imports"), table("arms_exports", ["arms_imports"]),
  ], ["USA", "RUS", "FRA", "IND"]),
  make("Sanctions", ["military"], "Sanctions in force on each country (by countries, the UN or the EU), beside a table of who is sanctioned most", "2h", [
    map("sanctions_active"), table("sanctions_active"),
  ], ["RUS", "IRN", "PRK"], { split: WIDE_MAP }),
  make("Indo-Pacific: AUKUS, Quad and ANZUS", ["military", "nz"], "AUKUS, the Quad and ANZUS on one map over the Pacific, with military bases and sea borders, in Signal", "1",
    [plain({ layerIds: ["alliances", "military_bases", "eez_lines"], ms: "signal" })], [], { at: "150,-5,2.2", mo: "", bl: "aukus,quad,anzus" }),
  make("Bases round the world: map and list", ["military"], "Military bases (in hexagons zoomed out), beside a table of the bases in view by kind and country", "2h", [
    plain({ layerIds: ["military_bases"], hexIds: ["military_bases"] }), places("military_bases"),
  ], [], { at: WORLD, split: WIDE_MAP }),
  make("Peace and safety", ["military"], "The Global Peace Index score and the murder rate on two maps, and both in a table", "3", [
    map("lwb_peace_index"), map("homicide_rate"), table("lwb_peace_index", ["homicide_rate"]),
  ], ["NZL", "AUS", "GBR", "USA"]),
  make("Military planes now, worldwide", ["military", "live"], "Military planes in the air now (in hexagons when crowded) over the flight information regions", "1",
    [plain({ layerIds: ["live_military", "airspace"], hexIds: ["live_military"] })], [], { at: WORLD }),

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
  make("Earthquakes: map and list", ["hazards"], "Earthquakes this year round the Pacific, beside a table of those in view (magnitude, depth, date)", "2h", [
    plain({ layerIds: ["earthquakes", "plate_boundaries"] }), places("earthquakes"),
  ], [], { at: "170,0,1.6", win: "1y", split: WIDE_MAP }),
  make("Volcanoes: map and list", ["hazards"], "Volcanoes and plate boundaries over the Ring of Fire, beside a table of the volcanoes in view", "2h", [
    plain({ layerIds: ["volcanoes", "plate_boundaries"] }), places("volcanoes"),
  ], [], { at: "140,10,2", split: WIDE_MAP }),
  make("Air now", ["hazards"], "Air quality in big cities this hour, with yesterday's smoke, dust and haze", "1",
    [plain({ layerIds: ["air_now", "smoke"] })], [], { at: "100,25,2.4" }),
  make("Waves and swell", ["hazards", "nz"], "Waves and swell round New Zealand on two linked maps, for the hour on the weather bar", "2h",
    (["wx_waves", "wx_swell"] as LayerId[]).map((id) => plain({ layerIds: [id] })), [], { at: NZ }),
  make("Climate zones", ["hazards"], "Climate zones over shaded relief, beside the temperature forecast", "2h", [
    plain({ layerIds: ["climate_zones"], bg: "relief" }), plain({ layerIds: ["wx_temp"] }),
  ], [], { at: WORLD }),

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
  make("Ships now: map and list", ["live"], "Ships in view round Singapore, beside the ships table (name, kind, speed, where bound)", "2h", [
    plain({ layerIds: ["live_ships"] }), live("ships"),
  ], [], { at: "103.8,1.25,9", split: WIDE_MAP }, ["AISSTREAM_API_KEY"]),
  make("Planes now: map and list", ["live"], "Planes in view round Sydney, beside the planes table", "2h", [
    plain({ layerIds: ["live_planes", "airports"] }), live("planes"),
  ], [], { at: "151.2,-33.9,7.5", split: WIDE_MAP }, ["OPENSKY_CLIENT_ID"]),
  make("Airports busy now", ["live"], "Airports by their busiest hour against their limit, with planes now, over Europe", "1",
    [plain({ layerIds: ["airport_busy", "live_planes"] })], [], { at: "8,50,4.4" }, ["OPENSKY_CLIENT_ID"]),
  make("Trains now (Auckland)", ["live", "nz"], "Auckland's trains now on the metro and rail lines", "1",
    [plain({ layerIds: ["live_trains", "transit_lines", "transit_stations"] })], [], { at: "174.77,-36.87,11" }, ["AT_API_KEY"]),
  make("Road traffic now", ["live", "nz"], "Traffic speed now against free flow, with the official road counters, over Auckland", "1",
    [plain({ layerIds: ["road_traffic", "count_sites"] })], [], { at: "174.8,-36.88,10.5" }, ["TOMTOM_API_KEY"]),
  make("Weather now wall", ["live", "hazards"], "Four linked maps: rain radar, satellite clouds, moving wind lines and weather warnings", "4",
    (["wx_radar", "wx_satellite", "wx_windlines", "weather_warnings"] as LayerId[]).map((id) => plain({ layerIds: [id] })), [], { at: "160,-30,3" }),
  make("Cameras of the world", ["live"], "Every public camera the app knows, counted in hexagons when zoomed out", "1",
    [plain({ layerIds: ["live_cameras"], hexIds: ["live_cameras"] })], [], { at: WORLD }),
  make("World radio", ["live"], "Radio stations round the world with where it is night now; click one and press Play", "1",
    [plain({ layerIds: ["radio", "night"] })], [], { at: WORLD }),

// ---- Satellite and close-up
  make("Big events now", ["satellite", "hazards"], "The big events being followed, earthquakes and disasters of the last 30 days", "1",
    [plain({ layerIds: ["big_events", "earthquakes", "disaster_events"] })], [], { at: WORLD, win: "30d" }),
  make("New Maxar pictures", ["satellite"], "Where Maxar (Vantor) and Planet have released sharp disaster pictures (new ones bright) and the disasters, on satellite", "1",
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
  make("Projects being built", ["satellite"], "The big projects you watch, coloured by stage, with possible new buildings and bare ground, on satellite", "1",
    [plain({ layerIds: ["projects_building", "building_changes"], bg: "satellite" })], [], { at: WORLD }),
  make("Spotted by AI", ["satellite", "nz"], "What your local model spotted in area scans, with land change worked out here", "1",
    [plain({ layerIds: ["ai_spotted", "land_change"] })], [], { at: NZ }),
  make("Clouds now from satellite", ["satellite", "live"], "Clouds from satellite now, storms active and where it is night", "1",
    [plain({ layerIds: ["wx_satellite", "storms_active", "night"] })], [], { at: "160,-20,2" }),
  make("Coral from space", ["satellite"], "Marine heatwaves and coral bleaching alerts over the Great Barrier Reef, on satellite", "1",
    [plain({ layerIds: ["marine_heat", "coral_alerts", "ne_reefs"], bg: "satellite" })], [], { at: "147,-18,5" }),
  make("Land cover from above", ["satellite"], "The land cover picture with rivers and lakes, over Africa", "1",
    [plain({ layerIds: ["rivers", "ne_lakes"], bg: "landcover" })], [], { at: "20,0,2.6" }),

// ---- History and places
  make("Cold War 1985", ["history", "military"], "NATO filled and the Warsaw Pact outlined on the borders of July 1985, in Signal", "1",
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
  make("Rome at its height (117)", ["history"], "The world in 117, when Rome was biggest, with events within 25 years", "1",
    [plain({ layerIds: ["history_world"] })], [], { at: "15,38,3", hy: 117 }),
  make("The world in 1000", ["history"], "The world's states and empires in the year 1000", "1",
    [plain({ layerIds: ["history_world"] })], [], { at: "60,30,1.6", hy: 1000 }),
  make("Europe in September 1939", ["history"], "Europe's borders as the Second World War began, with events of the time, in Signal", "1",
    [plain({ layerIds: ["history_world", "borders_then"], ms: "signal" })], [], { at: "15,50,3.4", hy: 1939, mo: "1939-09" }),
  make("The world in 1945", ["history"], "Borders as the Second World War ended, with events of the time", "1",
    [plain({ layerIds: ["history_world", "borders_then"] })], [], { at: WORLD, hy: 1945, mo: "1945-09" }),
  make("Cold War at its height (1962)", ["history", "military"], "NATO filled and the Warsaw Pact outlined on the borders of October 1962, in Signal", "1",
    [plain({ layerIds: ["alliances", "borders_then"], ms: "signal" })], [], { at: "40,50,1.7", mo: "1962-10", bl: "nato,warsaw-pact" }),
  make("Heritage: map and list", ["history"], "World Heritage sites over Europe, beside a table of the sites in view", "2h", [
    plain({ layerIds: ["heritage_sites"] }), places("heritage_sites"),
  ], [], { at: "12,45,4", split: WIDE_MAP }),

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

