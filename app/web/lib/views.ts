// The views of every page that has more than one. One place for them, so the page, the menus, the browser tab's name
// and the search boxes all use the same names. Pages with seven or more list them down the left side in groups
// (components/SideTabs.tsx, SIDE_PAGES below); pages with fewer have one row of tabs (components/Tabs.tsx, ROW_PAGES).

// at: the address the view lives on, where a list covers more than one (Forecasts). hint: what it shows, in a line.
export type View = { id: string; label: string; hint?: string; at?: string };
// A group with an empty label shows its views without a heading.
export type ViewGroup = { label: string; views: View[] };
// Each view opens at <href>?<param>=<id> (param is "tab" where left out). own: each view is an address of its own, with nothing after it.
export type PageViews = { key: string; href: string; title: string; groups: ViewGroup[]; param?: string; own?: boolean };

type Row = [id: string, label: string, hint?: string, at?: string];
const g = (label: string, ...views: Row[]): ViewGroup => ({ label, views: views.map(([id, l, hint, at]) => ({ id, label: l, hint, at })) });

export const SATELLITE_VIEWS: PageViews = { key: "satellite", href: "/spotting", title: "Satellite", groups: [
  g("Start here",
    ["home", "What changed?", "New finds near the places you care about, from satellite pictures and ship tracking"]),
  g("Compare pictures",
    ["thennow", "Then and now", "Two pictures of one place from different years"],
    ["timelapse", "Timelapse", "One picture a year since 1984 (Landsat) or 2016 (Sentinel-2), played as a film"],
    ["watched", "Who watched here", "Every satellite that passed over a place this week, and the pictures they left"]),
  g("Change maps",
    ["change", "Land cover changes", "Land that changed from one kind of cover to another between two years"],
    ["water", "Water gained and lost", "Water that appeared or disappeared since the 1980s"],
    ["land", "New buildings and bare ground", "Possible new buildings, buildings gone and bare ground, year by year"]),
  g("Ships and disasters",
    ["events", "Disasters and events", "Pictures from before and after floods, fires, quakes and other big events"],
    ["darkships", "Dark ships", "Boats seen on radar that send no position, and ships gone silent at sea"],
    ["meetings", "Meetings and fishing", "Ships meeting at sea, and hours fished in each country's waters"]),
  g("My places",
    ["zones", "My zones", "Places you draw, each checked again on its own timetable"],
    ["fields", "My fields", "How green each of your fields is, against the same weeks of past years"],
    ["lidar", "Laser surveys (NZ)", "Tree height, buildings, slips and old earthworks from New Zealand's laser surveys"]),
  g("Industry and farming",
    ["projects", "Projects being built", "Power stations, mines, motorways and other big builds, checked every month"],
    ["shipyards", "Shipyards", "The world's big shipyards by radar, checked every month"],
    ["extract", "Flares and mines", "Gas burnt off at each flare and country, and mines growing or shrinking"],
    ["lights", "Night lights", "Light at night in cities, your places and disaster areas"],
    ["regions", "Farming regions and checks", "Is the farmland in each region greener or browner than usual?"]),
  g("Your local AI",
    ["ask", "Ask the picture", "What is here? Your local AI looks at the satellite picture and says"],
    ["scans", "Area scans", "Your local AI searches an area square by square for the things you tick"]),
] };

export const CLIMATE_VIEWS: PageViews = { key: "climate", href: "/climate", title: "Climate", groups: [
  g("",
    ["overview", "Overview", "Records in the newest figures, and the world beside your key countries"]),
  g("Warming",
    ["world", "Vital signs", "The world's temperature, greenhouse gases and warming stripes"],
    ["map", "Map and rankings", "Emissions and temperatures by country, on a map and in order"]),
  g("Weather and zones",
    ["weather", "Weather by month", "Usual temperature and rain through the year, up to four countries side by side"],
    ["skill", "Forecast accuracy", "Which weather forecast has been most right, region by region and city by city"],
    ["zones", "Climate zones", "Every place's kind of climate in the past, now and later this century"]),
  g("Ice and oceans",
    ["ice", "Sea ice", "Arctic and Antarctic sea ice through the year, against every year since 1978"],
    ["oceans", "Sea level, ocean heat, ice sheets", "How fast the sea is rising and warming, and how much ice the land has lost"]),
  g("Storms and El Niño",
    ["storms", "Storms and alerts", "Tropical storms now and since 1980, and disaster alerts"],
    ["enso", "El Niño", "El Niño or La Niña now, their history since 1950, and what they usually bring"]),
  g("Nature and pledges",
    ["nature", "Nature", "What is being lost, what is arriving and what is recovering"],
    ["policy", "Net zero, pledges and carbon prices", "Each country's net zero target, how firm it is, and what carbon costs there"]),
] };

export const TRANSPORT_VIEWS: PageViews = { key: "transport", href: "/transport", title: "Transport", groups: [
  g("Sea and ports",
    ["sea", "Sea", "Straits, canals, ports and shipping lanes, and what blocks them"],
    ["pressure", "Port pressure", "How busy each port and strait is against its own normal, week by week"],
    ["strikes", "Strike watch", "When port workers' agreements run out, and how likely a strike is"],
    ["goods", "Goods by port", "What goes in and out of each port, and where it comes from or goes"]),
  g("Air",
    ["air", "Air", "Passengers and freight by country, and the busiest airports"],
    ["routes", "Routes flown", "Every route flown between airports, counted each day"],
    ["far", "How far by air", "How long it takes to fly from one airport to everywhere else"]),
  g("Roads, rail and rivers",
    ["congestion", "Congestion", "How busy airports, roads and trains are"],
    ["rail", "Rail", "The main rail lines, and the freight and people they carry"],
    ["rivers", "Rivers and canals", "Rivers, river basins and waterways, and the freight on them"],
    ["accidents", "Accidents", "Air, sea and rail accidents, and road deaths per person"]),
  g("Cables and pipelines",
    ["networks", "Cables and pipelines", "Undersea cables, gas and oil pipelines, and cuts to them"],
    ["whatif", "What if it's cut", "Which countries lean most on a strait, a cable or a pipeline"]),
] };

export const SECTORS_VIEWS: PageViews = { key: "sectors", href: "/sectors", title: "Sectors", groups: [
  g("",
    ["overview", "Overview", "The world's industries at a glance: this month's prices, trade, and who dominates"],
    ["sectors", "Every sector", "Each industry with its stages, from raw material to product"]),
  g("Who makes it",
    ["leaders", "Who leads", "Which country makes the most of each mineral"],
    ["mines", "Mines", "The world's big mines, and how long a new one takes"],
    ["fields", "Oil and gas fields", "The world's big oil and gas fields, and how they run down"],
    ["shipyards", "Shipyards", "Who builds the world's ships, by country and by yard"],
    ["supplier", "If a supplier stops", "Who leans most on one seller, and who else could fill the gap"]),
  g("Prices and markets",
    ["prices", "Commodity prices", "Any prices on one chart, and who gains and pays when one moves"],
    ["markets", "Markets", "Bond yields, currencies, share prices and main commodities in one place"]),
  g("By country",
    ["country", "By country", "What one country makes, sells and buys in every sector"],
    ["compare", "Compare", "Up to four sectors you pin, side by side"]),
] };

// Four addresses share this list, so 25 views read as one page: /predictions, /outlook, /crowd and /forecasts.
export const FORECAST_VIEWS: PageViews = { key: "forecasts", href: "/predictions", title: "Forecasts", groups: [
  g("What's coming",
    ["coming", "Coming up", "Every prediction still open: the app's own forecasts, your log and the crowd's chances, by when they are due"],
    ["disagree", "Where they disagree", "Questions several voices answer, where they sit furthest apart"],
    ["calendar", "Release calendar", "Figures and rate decisions coming up, in New Zealand time", "/outlook"]),
  g("Outlook",
    ["trouble", "Trouble ahead", "Every country in one table: the app's latest chance of each kind of trouble", "/outlook"],
    ["recession", "Recession odds", "The chance that a recession starts within the next year", "/outlook"],
    ["nowcasts", "Nowcasts", "This quarter's growth, estimated before the official figure comes out", "/outlook"],
    ["nzcast", "NZ visitors and trade", "New Zealand's visitors and goods trade for the months not published yet", "/outlook"],
    ["attention", "Wikipedia attention", "How many people read each country's Wikipedia article", "/outlook"]),
  g("The crowd",
    ["topics", "Questions by topic", "The busiest open questions on each topic and your country: Polymarket, Metaculus and Manifold", "/crowd"],
    ["questions", "Every question", "Every open or settled question, with filters", "/crowd"],
    ["moves", "Biggest moves", "Open yes or no questions whose chance moved most", "/crowd"],
    ["events", "Events against predictions", "Questions that have resolved, and what the crowd said beforehand", "/crowd"],
    ["pundits", "Pundits", "Named forecasters and how often their calls came true", "/crowd"],
    ["conflict", "Conflict forecasts", "Expected deaths in conflict for every country, month by month (ViEWS)", "/crowd"]),
  g("Make a forecast",
    ["ai", "AI forecaster", "Your local AI's own forecasts, with a second model checking each one"],
    ["whatif", "Population what-if", "Change fertility, life expectancy or migration and see how the population would differ", "/forecasts"],
    ["stat", "Statistical forecast", "A forecast of any figure: simple models tried against the past, and the best one used", "/forecasts"],
    ["synth", "Synthetic comparison", "Did an event change a country's path? What might have happened without it", "/forecasts"]),
  g("How it went",
    ["back", "Look back", "Every prediction that came due, beside what happened"],
    ["record", "Track record", "How good each model and forecaster has been, against a plain guess"],
    ["track", "Official forecasters", "How far the IMF's, OECD's and World Bank's past forecasts were from what happened", "/forecasts"],
    ["base", "Base rates", "Before guessing: how often has it happened before?"],
    ["health", "Forecast health", "Is each of the app's forecasts running?"]),
  g("Yours",
    ["log", "Your log", "Every prediction you add: your own, an expert's, the app's or a crowd site's"],
    ["watchlist", "Watchlist", "Lines to watch: a figure crossing a level, or a question moving fast"]),
] };

export const LONG_VIEWS: PageViews = { key: "long", href: "/long", title: "Long history", groups: [
  g("Over the years",
    ["charts", "Long charts", "Long-run figures for the world and each country"],
    ["map", "World map by year", "The borders of the world in any year"],
    ["voyages", "Voyages", "The great voyages of exploration, stop by stop"],
    ["weapons", "Weapons", "When each weapon first appeared, and when it was common"]),
  g("Empires and rulers",
    ["empires", "Age of empires", "How big each empire was, and for how long"],
    ["ruled", "Who ruled where", "Which powers held a place through time"],
    ["thennow", "Empires then and now", "Rise and fall, lined up at each power's peak"]),
  g("Rise and fall",
    ["factors", "Eight factors", "The eight measures of a leading power"],
    ["bigcycles", "Big cycles", "Where countries might be in the big cycle, rise and decline, and the long debt cycle"]),
] };

export const LAND_VIEWS: PageViews = { key: "land", href: "/land", title: "Land", groups: [
  g("How land is used",
    ["use", "Land use", "Cropland, pasture and forest by country or for the world, back to 1700"],
    ["where", "Where the land goes", "Earth's surface down to the farmland that feeds us"],
    ["compare", "Compare countries", "Two to four countries side by side, each with its land cover"],
    ["maps", "Land cover maps", "Land cover for every year, and what changed between two years"]),
  g("Farming and climate",
    ["crops", "Top crops", "The crop grown on the most land in each country"],
    ["food", "Who grows the most", "Which country produces the most of each food"],
    ["climate", "Land and climate", "Land change beside temperature, fires and emissions"]),
  g("Trees and places",
    ["trees", "Trees", "Tree cover and what is lost each year, and trees in cities"],
    ["cities", "Cities", "About 11,000 urban centres and how they have grown"],
    ["nz", "New Zealand", "New Zealand's land cover at every survey, and what changed"]),
] };

export const ECONOMY_VIEWS: PageViews = { key: "economy", href: "/economy", title: "Economy", groups: [
  g("The world",
    ["world", "World now", "The world economy today: latest releases, prices and growth"],
    ["grid", "World grid", "Every country's latest figures side by side; press a name for its economy page"],
    ["indicators", "Indicators", "A board for each economic figure"]),
  g("What moves it",
    ["banks", "Central banks", "Rates and the next decisions"],
    ["cycles", "Cycles", "Where each economy sits in the business cycle"],
    ["shocks", "Shocks", "Past shocks lined up to compare"]),
  g("Trade",
    ["trade", "Trade", "What countries buy and sell, and from whom"]),
] };

export const LIVE_VIEWS: PageViews = { key: "live", href: "/live", title: "Ships and planes", groups: [
  g("Ships",
    ["ships", "Ships", "Every ship seen: kind, flag, size, where from and where to"],
    ["ship-counts", "Ship counts", "The same ships, counted; press a row to list them"],
    ["schedules", "Schedules", "Ships coming and going: booked times against what was seen"],
    ["ports", "Ports", "One port over time: who called, on time or late, and how long they stayed"],
    ["services", "Services", "The fixed loops container lines sail, learned from port calls"]),
  g("Planes",
    ["planes", "Planes", "The planes in view now"],
    ["plane-counts", "Plane counts", "The same planes, counted; press a row to list them"],
    ["emergencies", "Emergencies", "Planes that sent an emergency code, and what became of them"]),
] };

export const DATA_VIEWS: PageViews = { key: "data", href: "/data", title: "Data status", groups: [
  g("Now",
    ["status", "Needs a look", "What failed, stopped or changed in the last refreshes"],
    ["refreshes", "Refresh history", "Every refresh: what came in, what failed and how long it took"],
    ["builds", "Builds and checks", "The builds kept, the checks each one has to pass, and going back to an earlier one"]),
  g("What is loaded",
    ["datasets", "Datasets", "Every dataset with its release, countries and years; press one for its indicators and the copies kept"],
    ["quality", "Quality", "How many figures earn each grade, by topic and by source, and what changed"],
    ["disagree", "Where sources disagree", "Figures that two sources put far apart"],
    ["storage", "Storage", "How much room the data takes, and freeing some of it"]),
  g("Sources",
    ["sources", "Every source", "When each last worked and how its last 90 days went; refresh one, or switch it off"],
    ["fetch", "How each is fetched", "From its site, through your own browser or from a file you save, and changing that"],
    ["files", "Files you save yourself", "What to download by hand, and the inbox that files it for you"],
    ["keys", "Keys you can add", "Free keys that switch more sources on"]),
] };

export const SIDE_PAGES: PageViews[] = [SATELLITE_VIEWS, CLIMATE_VIEWS, TRANSPORT_VIEWS, SECTORS_VIEWS, FORECAST_VIEWS, LONG_VIEWS, LAND_VIEWS, ECONOMY_VIEWS, LIVE_VIEWS, DATA_VIEWS];

// ------------------------------------------------------------------ pages with one row of tabs
const row = (href: string, title: string, views: Row[], more: Partial<PageViews> = {}): PageViews => ({ key: href.slice(1), href, title, groups: [g("", ...views)], ...more });

export const EVENT_VIEWS = row("/events", "Events", [
  ["big", "Big events", "Quakes, storms, floods and other big events, with everything the app saved about each"],
  ["year", "Year at a glance", "Everything that happened in a year, by month, on a map or in totals"],
  ["around", "Around an event", "A figure in the years around an election, a coup, a World Cup or a disaster"],
  ["mine", "Your milestones", "Dates of your own, to show on the charts"]]);

export const STRESS_VIEWS = row("/stress", "Stress now", [
  ["now", "Now", "Every country scored from 0 to 10, and what jumped this week"],
  ["building", "Building up", "Countries where the pressures are high and the fighting has not started"],
  ["past", "Past", "Each country's score month by month since 2018"]], { param: "view" });

export const WAR_VIEWS = row("/wars", "Wars", [
  ["current", "Current wars", "Every war now: sides and backers, deaths, and which way it is heading"],
  ["trackers", "War trackers", "One war in figures: equipment lost, the front line, deaths and aid"],
  ["pressures", "What comes before fighting", "Drought and other pressures that come before fighting, and how well they have foretold it"]]);

export const DISCOVER_VIEWS = row("/discover", "Discover", [
  ["finds", "Finds", "Interesting things found in the data"],
  ["news", "News", "News on your countries and figures"],
  ["interesting", "Interesting", "The ones you marked"],
  ["hidden", "Hidden", "The ones you hid"]]);

export const SHAPE_VIEWS = row("/shapes", "Map shapes", [
  ["true", "True size", "Drag countries about to see how big they really are"],
  ["equal", "Equal-area map", "Every country at its real area"],
  ["cartogram", "Cartogram", "Each country as a circle or square sized by a figure"],
  ["sizes", "Size in countries", "A world total told in countries"]]);

export const CITY_VIEWS = row("/cities", "Cities", [
  ["list", "List and map", "The world's cities: people now and in 2035, and what living there costs"],
  ["largest", "Largest cities through the years", "The biggest cities in any year, and how fast each grew"],
  ["stress", "City stress", "Each city scored on traffic, cost, health care, crime and air"]], { param: "view" });

export const COMPARE_VIEWS = row("/compare", "Compare", [
  ["places", "Places", "Countries, groups or regions side by side on any figure"],
  ["periods", "Two periods", "One place in two spans of years, or before and after an event"]]);

export const RELATIONSHIP_VIEWS = row("/relationships", "Relationships", [
  ["pairs", "Pairs of figures", "Which figures move together, and which tends to come first"],
  ["events", "Before and after events", "What usually followed past events"]]);

export const CONNECTION_VIEWS = row("/connections", "Connections", [
  ["web", "The whole web", "Which areas of data move together"],
  ["thing", "One thing", "A figure, sector or page with everything it touches"],
  ["search", "Search", "One word, and every kind of thing that matches"]]);

export const RELIGION_VIEWS = row("/religion", "Religion", [
  ["map", "Map and shares", "Each religion's share of the world over time, and by country"],
  ["scan", "Lines up with", "One religion measure against every figure"],
  ["links", "Links", "Religion against fighting, democracy and more, with other things taken into account"]]);

export const DISEASE_VIEWS = row("/disease", "Disease", [
  ["now", "Now", "The latest week in each country against what is usual"],
  ["seasons", "Seasons", "This season against earlier ones, week by week"],
  ["compare", "Compare", "The key countries on one scale"],
  ["long", "Long view", "Yearly cases, as far back as the records go"],
  ["causes", "Causes of death", "What people die of, per 100,000 people"],
  ["outbreaks", "Outbreaks", "WHO's reports of unusual outbreaks"]]);

export const TOURISM_VIEWS = row("/tourism", "Tourism", [
  ["visitors", "Visitors", "Visitors from abroad, and trips abroad"],
  ["money", "Money", "What visitors spend, and how much countries lean on it"],
  ["standing", "Sites and standing", "World Heritage sites, and how countries rank for travel"],
  ["nz", "New Zealand", "Who visits New Zealand, why, and what they spend"]]);

export const POLLUTION_VIEWS = row("/pollution", "Pollution", [
  ["air", "Air", "Fine particles, and smoke and dust from space"],
  ["water", "Water", "Safe drinking water, and wastewater treated before it reaches the sea"],
  ["ocean", "Ocean", "Plastic reaching the sea, and how much of the sea is protected"],
  ["borders", "Across borders", "Haze, smoke, dust and spills that crossed borders"]]);

export const SPACE_VIEWS = row("/space", "Solar system", [
  ["above", "From above", "The planets, asteroids and spacecraft on any date"],
  ["moons", "Planets and moons", "Every planet with its moons packed round it"],
  ["passes", "Space stations overhead", "When the space stations next pass over you"],
  ["orbit", "Earth orbit", "How crowded Earth orbit is getting"]], { param: "view" });

// Three addresses, one page. Episodes keeps its own switch between the typed-in ones and those found in the data.
export const SHOCK_VIEWS = row("/shocks", "Shocks and crises", [
  ["shocks", "Big shocks", "Oil embargoes, crashes, wars and pandemics on long timelines, lined up to compare"],
  ["episodes", "Episodes", "Big episodes from the Great Depression to the 2022 inflation, and those found in the data", "/episodes"],
  ["crises", "Financial crises", "Two centuries of banking crises, defaults, currency crashes and runaway inflation", "/crises"]], { own: true });

export const INVENTION_VIEWS = row("/inventions", "Inventions", [
  ["timeline", "Timeline", "From stone tools to large language models, in ten categories"],
  ["next", "Coming next", "Inventions expected in the coming years, and how sure the forecasts are"],
  ["along", "Changes over time", "Any measure, with the inventions along it"],
  ["list", "List", "Every invention: when, where and who"]]);

export const LEARN_VIEWS = row("/learn", "Learn", [
  ["guess", "Draw your guess", "Draw where you think a line went, then see where it did"],
  ["quiz", "Quiz", "Questions made fresh from the figures in the app"],
  ["hundred", "100 people", "The world, or any country, shrunk to 100 people"],
  ["tours", "Guided tours", "Short walks round the app"]]);

export const AI_VIEWS = row("/ai", "AI notes", [
  ["notes", "Questions and answers", "Every question asked of the local AI, with its answer"],
  ["stats", "Statistics", "Questions, words and speed for each model"]]);

export const SPEED_VIEWS = row("/speed", "Speed", [
  ["slowest", "Slowest", "The slowest of everything, and a guess at why"],
  ["api", "API calls", "How long each call takes"],
  ["page", "Pages", "How long each page takes to open"],
  ["layer", "Map layers", "How long each map layer takes to draw"],
  ["sweeps", "Sweeps", "Every page, call and layer timed in one go"],
  ["processes", "Processes", "What each part of the app is using now"]]);

export const ROW_PAGES: PageViews[] = [EVENT_VIEWS, STRESS_VIEWS, WAR_VIEWS, DISCOVER_VIEWS, SHAPE_VIEWS, CITY_VIEWS, COMPARE_VIEWS, RELATIONSHIP_VIEWS, CONNECTION_VIEWS, RELIGION_VIEWS,
  DISEASE_VIEWS, TOURISM_VIEWS, POLLUTION_VIEWS, SPACE_VIEWS, SHOCK_VIEWS, INVENTION_VIEWS, LEARN_VIEWS, AI_VIEWS, SPEED_VIEWS];

// ------------------------------------------------------------------ looking them up
// Every view with its page, its heading and the address it lives on.
const ALL = [...SIDE_PAGES, ...ROW_PAGES].flatMap((page) => page.groups.flatMap((x) => x.views.map((v) => {
  const path = v.at ?? page.href;
  return { ...v, page, group: x.label, path, href: page.own ? path : `${path}?${page.param ?? "tab"}=${v.id}` };
})));
const find = (p: PageViews, id: string) => ALL.find((v) => v.page === p && v.id === id);
export const viewHref = (p: PageViews, id: string) => find(p, id)?.href ?? p.href;
export const viewLabel = (p: PageViews, id: string) => find(p, id)?.label ?? id;
export const viewIds = (p: PageViews) => p.groups.flatMap((x) => x.views.map((v) => v.id));

// The page of views that an address belongs to, and the view that opens there when the address names none.
export const viewsPage = (path: string) => ALL.find((v) => v.path === path)?.page;
const OPENS_ON: Record<string, string> = { "/outlook": "trouble" }; // the others open on the first one listed
export const firstView = (path: string) => OPENS_ON[path] ?? ALL.find((v) => v.path === path)?.id;

// Every view with its own address, for the menus and the search boxes.
export const VIEW_ITEMS = ALL.map(({ label, hint, page, group, href }) => ({ label, hint, page, group, href }));
