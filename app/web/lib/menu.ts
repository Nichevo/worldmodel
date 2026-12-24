// The menu, and the names every page and view goes by: one place for the menu bar, the phone menu, All pages and the search.
import type { Settings } from "@/lib/api";
import { firstView, VIEW_ITEMS, viewsPage } from "@/lib/views";

// The menu in five groups. Each opens as a panel with its pages under headings (col); the group holding the page
// you are on is marked. Mine also lists your favourites and recent pages.
// The Map link always opens the map (the start page setting only decides what the app itself opens on).
// subs: a few of the page's own views, shown as small links under it so you can go straight there.
export type NavLink = { href: string; label: string; hint?: string; col?: string; subs?: { href: string; label: string }[] };
const under = (col: string, links: NavLink[]): NavLink[] => links.map((l) => ({ ...l, col }));
export const GROUPS: { label: string; hint: string; links: NavLink[] }[] = [
  { label: "Today", hint: "What is new, trouble now, and what is moving", links: [
    ...under("What's new", [
      { href: "/briefing", label: "Briefing", hint: "Everything new since the last refresh, in four lanes" },
      { href: "/records", label: "Records", hint: "New highs and lows: the highest or lowest since the figures began, or in 10 years, for your key countries or everywhere" },
      { href: "/discover", label: "Discover", hint: "Interesting finds in the data, and the news" },
      { href: "/events", label: "Events", hint: "Elections, coups, disasters and other dated events" },
    ]),
    ...under("Conflict and stress", [
      { href: "/stress", label: "Stress now", hint: "Every country scored 0-10 from fighting, unrest, outages, travel advice, news and CrisisWatch, with what jumped this week" },
      { href: "/crisiswatch", label: "CrisisWatch", hint: "Crisis Group's monthly ratings, on a map, with what was recorded each month" },
      { href: "/wars", label: "Wars", hint: "Every current war: sides and backers, deaths, where the fighting is and which way it is heading; plus war trackers" },
      { href: "/sanctions", label: "Sanctions now", hint: "Who sanctions whom today, by target country and list (OpenSanctions); search a name" },
    ]),
    ...under("Live", [
      { href: "/live", label: "Ships and planes", hint: "Every ship seen and the planes in view, as tables: kind, flag, size, where from and where to" },
      { href: "/cameras", label: "Cameras", hint: "The camera wall: the public cameras you picked on the map, side by side with their latest pictures" },
      { href: "/screen", label: "Screen mode", hint: "The whole window, turning through what is new, your boards, records and a map: for a spare screen" },
    ]),
  ] },
  { label: "Explore", hint: "Maps, comparisons and topic pages", links: [
    ...under("Maps and places", [
      { href: "/", label: "Map", hint: "The world map: any figure by colour, layers of things on top, and any year" },
      { href: "/area", label: "Draw an area", hint: "Draw a circle, box or shape and see the people, places, crops and animals inside it" },
      { href: "/shapes", label: "Map shapes", hint: "True size, the equal-area map, cartograms and totals told in countries" },
      { href: "/regions", label: "Regions inside a country", hint: "US states and counties, New Zealand's regions: a map and every figure, each with its rank" },
      { href: "/cities", label: "Cities", hint: "The world's cities: people now and in 2035, what living there costs, stress, and the largest through the years", subs: [{ href: "/prices", label: "Compare prices" }] },
      { href: "/zones", label: "Beyond borders", hint: "Antarctica, the Arctic, space and the high seas: places no one country owns" },
      { href: "/layers", label: "Map layers in detail", hint: "Every layer of the map, counted: how many each country has, per million people and by size, with the list behind each count" },
    ]),
    ...under("Compare and look up", [
      { href: "/compare", label: "Compare", hint: "Countries, groups or regions side by side on any figure, one place in two spans of years, or before and after an event" },
      { href: "/alike", label: "Countries like this one", hint: "The nearest countries on a set of figures, decade by decade, and countries that move alike" },
      { href: "/scorecard", label: "Scorecard", hint: "Life in the countries you pick: health, health care, water, air, work and safety, coloured by rank, with the best starred" },
      { href: "/relationships", label: "Relationships", hint: "Which figures move together, which tends to come first, and what followed past events" },
      { href: "/connections", label: "Connections", hint: "How everything joins up: areas of data that move together, and any figure, sector or page with its sources, forecasts, news and the places that use it" },
      { href: "/topics", label: "Topics", hint: "Every subject with a page of its own, and the figures it gathers" },
      { href: "/indicators", label: "Indicators", hint: "Every figure from every source, with a preview and a switch for whether menus list it" },
      { href: "/pages", label: "All pages", hint: "Every page in the app, grouped, with a filter box" },
    ]),
    ...under("Money and trade", [
      { href: "/economy", label: "Economy", hint: "The economy hub: the world economy now, every country's latest figures side by side, a full economy page per country and a board per figure", subs: [{ href: "/economy?tab=banks", label: "Central banks" }, { href: "/economy?tab=trade", label: "Trade" }, { href: "/economy?tab=cycles", label: "Cycles" }] },
      { href: "/currencies", label: "Currencies", hint: "Every currency priced in the one you pick, with day, month and year changes, trade-weighted, cheap or dear, rate gap and the commodity it follows" },
      { href: "/sectors", label: "Sectors", hint: "One industry across the world stage by stage, commodity prices and markets, and what each country makes and sells", subs: [{ href: "/sectors?tab=prices", label: "Commodity prices" }, { href: "/sectors?tab=leaders", label: "Who leads" }, { href: "/sectors?tab=mines", label: "Mines" }] },
      { href: "/transport", label: "Transport", hint: "Ports, chokepoints, airports, rivers, cables, pipelines and accidents", subs: [{ href: "/transport?tab=sea", label: "Sea" }, { href: "/transport?tab=air", label: "Air" }, { href: "/transport?tab=rail", label: "Rail" }, { href: "/transport?tab=networks", label: "Cables and pipelines" }] },
      { href: "/storage", label: "Oil and gas stocks", hint: "Europe's gas storage, US oil and gas stocks and every country's, this year against the years before" },
    ]),
    ...under("People and power", [
      { href: "/religion", label: "Religion", hint: "Each religion's share over time and on the map, and what goes with it" },
      { href: "/languages", label: "Languages", hint: "The most spoken languages, where each is spoken, and how many each country is losing" },
      { href: "/disease", label: "Disease", hint: "Flu, COVID, RSV, measles: now against usual, seasons, outbreaks" },
      { href: "/laws", label: "Laws", hint: "One rule or crime figure on a world map, a year at a time, with when each country changed" },
      { href: "/tourism", label: "Tourism", hint: "Visitors, what they spend, World Heritage sites" },
      { href: "/military", label: "Military strength", hint: "Troops, aircraft, tanks, ships and budgets side by side, with ranks (Global Firepower)" },
      { href: "/groups", label: "Alliances and blocs", hint: "Every alliance, union and bloc: kind, members, observers, partners and candidates, and its share of the world" },
      { href: "/flows", label: "Flows", hint: "Arcs between countries: migrants, refugees, tourists, arms, electricity, sanctions and NZ trade" },
    ]),
    ...under("Planet", [
      { href: "/climate", label: "Climate", hint: "Vital signs, climate zones now and ahead, storms, El Niño, nature lost and recovering", subs: [{ href: "/climate?tab=weather", label: "Weather by month" }, { href: "/climate?tab=ice", label: "Sea ice" }, { href: "/climate?tab=storms", label: "Storms and alerts" }] },
      { href: "/pollution", label: "Pollution", hint: "Air, water, the ocean, and pollution that crosses borders" },
      { href: "/land", label: "Land", hint: "Land use since 1700, city outlines, trees, New Zealand land cover", subs: [{ href: "/land?tab=crops", label: "Top crops" }, { href: "/land?tab=maps", label: "Land cover maps" }, { href: "/land?tab=trees", label: "Trees" }, { href: "/land?tab=nz", label: "New Zealand" }] },
      { href: "/spotting", label: "Satellite", hint: "What changed, seen from space: near places you watch, in the news, for a commodity; then and now pictures, change maps and your local AI", subs: [{ href: "/spotting?tab=home", label: "What changed?" }, { href: "/spotting?tab=zones", label: "My zones" }, { href: "/spotting?tab=lights", label: "Night lights" }, { href: "/spotting?tab=shipyards", label: "Shipyards" }, { href: "/spotting?tab=thennow", label: "Then and now" }] },
      { href: "/space", label: "Solar system", hint: "Planets on any date, asteroids by what they are made of, and where spacecraft have flown" },
    ]),
    ...under("Past and learning", [
      { href: "/long", label: "Long history", hint: "Empires, borders over time, people since 10,000 BC, the eight factors, the big cycle and debt cycles", subs: [{ href: "/long?tab=map", label: "World map by year" }, { href: "/long?tab=empires", label: "Age of empires" }, { href: "/long?tab=ruled", label: "Who ruled where" }] },
      { href: "/shocks", label: "Shocks and crises", hint: "Oil embargoes, crashes, wars and pandemics on long timelines; big episodes from the Great Depression to the 2022 inflation; and two centuries of financial crises", subs: [{ href: "/shocks", label: "Big shocks" }, { href: "/episodes", label: "Episodes" }, { href: "/crises", label: "Financial crises" }] },
      { href: "/inventions", label: "Inventions", hint: "Inventions over time in ten categories, how each spread and the changes seen around it" },
      { href: "/stories", label: "Stories", hint: "Short visual stories from your own figures: the fertility fall, electricity, exploding cities, the Arctic, NZ in numbers" },
      { href: "/learn", label: "Learn", hint: "Draw your guess, a quiz from your own figures, and guided tours round the app" },
    ]),
  ] },
  // The headings here are the ones on the list beside the forecast pages (FORECAST_VIEWS in lib/views.ts).
  { label: "Predict", hint: "Forecasts: what is coming up, what the crowd expects, making your own, and how past calls went", links: [
    ...under("What's coming", [
      { href: "/predictions?tab=coming", label: "Coming up", hint: "What the app, the crowd and you expect next: the next 48 hours, week, month and year" },
      { href: "/predictions?tab=disagree", label: "Where they disagree", hint: "Questions several voices answer, where they sit furthest apart" },
      { href: "/outlook?tab=calendar", label: "Release calendar", hint: "Figures and rate decisions coming up, in New Zealand time" },
      { href: "/outlook?tab=trouble", label: "Trouble ahead", hint: "Every country in one table: the app's latest chance of each kind of trouble" },
      { href: "/outlook?tab=recession", label: "Recession odds", hint: "The chance that a recession starts within the next year" },
      { href: "/outlook?tab=nowcasts", label: "Nowcasts", hint: "This quarter's growth, estimated before the official figure comes out" },
    ]),
    ...under("The crowd", [
      { href: "/crowd?tab=topics", label: "Questions by topic", hint: "Polymarket, Metaculus and Manifold: the busiest open questions on each topic and your country" },
      { href: "/crowd?tab=pundits", label: "Pundits", hint: "Named forecasters and how often their calls came true" },
      { href: "/crowd?tab=conflict", label: "Conflict forecasts", hint: "Expected deaths in conflict for every country, month by month (ViEWS)" },
    ]),
    ...under("Make a forecast", [
      { href: "/predictions?tab=ai", label: "AI forecaster", hint: "Your local AI's own forecasts, with a second model checking each one" },
      { href: "/forecasts?tab=whatif", label: "Population what-if", hint: "Change fertility, life expectancy or migration and see how the population would differ" },
      { href: "/forecasts?tab=stat", label: "Statistical forecast", hint: "A forecast of any figure: simple models tried against the past, and the best one used" },
    ]),
    ...under("How it went", [
      { href: "/predictions?tab=back", label: "Look back", hint: "Every call kept with its reasons, what happened, right or wrong" },
      { href: "/predictions?tab=record", label: "Track record", hint: "How good each model and forecaster has been, against a plain guess" },
      { href: "/predictions?tab=base", label: "Base rates", hint: "Before guessing: how often has it happened before?" },
      { href: "/predictions?tab=log", label: "Your log", hint: "Every prediction you add: your own, an expert's, the app's or a crowd site's" },
      { href: "/predictions?tab=watchlist", label: "Watchlist", hint: "Lines to watch: a figure crossing a level, or a question moving fast" },
    ]),
    ...under("Also looking ahead", [
      { href: "/wars?tab=pressures", label: "What comes before fighting", hint: "Drought and other pressures that come before fighting: map, watch list and how well they have foretold it" },
      { href: "/inventions?tab=next", label: "Inventions coming next", hint: "Inventions expected in the coming years and how sure the forecasts are" },
    ]),
  ] },
  { label: "Mine", hint: "Your favourites, recent pages, and what you kept, looked at and asked", links: under("Kept", [
    { href: "/boards", label: "Boards", hint: "Pages of your own: live charts, figures, countries and pictures pinned from anywhere" },
    { href: "/notes", label: "Notes", hint: "Your notes on chart points, dates, countries and map spots" },
    { href: "/highlights", label: "Highlights", hint: "Text, charts, maps, tables and AI answers you kept, with your tags and notes" },
    { href: "/history", label: "History", hint: "What you opened and looked at, by day; star an entry to keep it" },
    { href: "/ai", label: "AI notes", hint: "Every question asked of the local AI, with its answer, speed and your rating" },
  ]) },
  { label: "Data", hint: "Sources, what is loaded, and settings", links: [
    ...under("Use the data", [
      { href: "/query", label: "Query", hint: "Ask across the data in plain words: power plants in three countries above 500 MW, countries over a GDP, things inside a drawn area" },
      { href: "/find", label: "Find data", hint: "Search open data portals worldwide (Dateno) for topics the app does not hold yet" },
      { href: "/guide", label: "Source guide", hint: "Every source: what we get, the columns and their units, example rows, and how its API works" },
      { href: "/sources", label: "Sources compared", hint: "Where two sources publish the same figure, how far apart they are" },
      { href: "/glossary", label: "Glossary", hint: "The terms the charts use" },
      { href: "/research", label: "Research library", hint: "Every study the research notes cite: what it found, where the app uses it, and whether it agrees" },
      { href: "/api-access", label: "API", hint: "Use the app's data from scripts, Python, Excel or an AI assistant" },
      { href: "/console", label: "Data console", hint: "Ask the warehouse questions in SQL, read-only (switched on in Settings)" },
    ]),
    ...under("Look after it", [
      { href: "/todo", label: "To do", hint: "Files to save, sources failing, keys and forms: what the data needs from you" },
      { href: "/data", label: "Data status", hint: "What needs a look first, then every dataset, source, file to save and key: what is loaded, how old it is and what failed" },
      { href: "/web-sources", label: "Web sources", hint: "Sources read from web pages or saved from your own browser: read now, check, pages to save, moved pages" },
      { href: "/selfcheck", label: "Self check", hint: "Check every page, map layer, API call and collector in one go" },
      { href: "/speed", label: "Speed", hint: "The slowest pages, API calls and map layers on this PC, why, and where the time goes" },
      { href: "/settings", label: "Settings", hint: "Switches for how the app behaves, and the limits the data side keeps to" },
    ]),
  ] },
];

const pageOf = (href: string) => href.split("?")[0];
const isView = (href: string) => href.includes("?");

// Pages that only change things, left out of the menus for view-only visitors.
const CHANGES = new Set(["/settings", "/console", "/api-access", "/todo", "/web-sources", "/selfcheck"]);
// Whether a page is offered at all: some are switched on in Settings, and view-only visitors do not see the ones that change things.
export const isOffered = (href: string, s: Settings, viewOnly: boolean) => {
  const page = pageOf(href);
  return !(page === "/shapes" && !s.map_true_size) && !(page === "/console" && !s.data_console) && !(page === "/find" && !s.find_data) && !(viewOnly && CHANGES.has(page));
};

// Whether an address is the page (or the view, when the address names one) you are on.
export const isOn = (path: string, href: string, search = "") => {
  const [base, query] = href.split("?");
  const onPath = base === "/" ? path === "/" : path === base || path.startsWith(`${base}/`);
  if (!onPath || !query) return onPath;
  if (path !== base) return false; // a page under it (one country's economy) is on none of its views
  const have = new URLSearchParams(search);
  const key = viewsPage(base)?.param ?? "tab";
  return [...new URLSearchParams(query)].every(([k, v]) => (have.get(k) ?? (k === key ? firstView(base) : null)) === v);
};

// The groups to mark for where you are: those that name the open view ("What comes before fighting" is
// Predict's, not Today's), else those with the page, else those with another of its views.
export function groupsOn(path: string, search = ""): string[] {
  const having = (test: (href: string) => boolean) => GROUPS.filter((g) => g.links.some((l) => test(l.href) || l.subs?.some((x) => test(x.href)))).map((g) => g.label);
  return [(h: string) => isView(h) && isOn(path, h, search), (h: string) => !isView(h) && isOn(path, h), (h: string) => isOn(path, pageOf(h))]
    .map(having).find((x) => x.length) ?? [];
}

// A page's name: the one title of the pages that share their views (Forecasts, Shocks and crises), else its name in the menu.
const PAGE_LINKS = GROUPS.flatMap((g) => g.links).filter((l) => !isView(l.href));
export const pageName = (path: string) => viewsPage(path)?.title
  ?? PAGE_LINKS.find((l) => isOn(path, l.href) || l.subs?.some((x) => !isView(x.href) && isOn(path, x.href)))?.label;

// Every page, every view of a page, and every direct link in the menus, for the search boxes (the menu bar's box
// and Ctrl+K): "Night lights" finds Satellite › Industry and farming.
export type JumpItem = { label: string; detail: string; about?: string; href: string; view: boolean };
export const JUMP_ITEMS: JumpItem[] = (() => {
  const seen = new Set<string>();
  const out: JumpItem[] = [];
  // a page and its first view can share an address (Shocks and crises opens on Big shocks), so each is listed; a view is listed once
  const put = (i: JumpItem) => { const k = `${i.view} ${i.href}`; if (!seen.has(k)) { seen.add(k); out.push(i); } };
  GROUPS.forEach((g) => g.links.filter((l) => !isView(l.href)).forEach((l) => put({ label: l.label, detail: l.hint ?? g.label, href: l.href, view: false })));
  VIEW_ITEMS.forEach((v) => put({ label: v.label, detail: [v.page.title, v.group].filter(Boolean).join(" › "), about: v.hint, href: v.href, view: true }));
  GROUPS.forEach((g) => g.links.forEach((l) => {
    if (isView(l.href)) put({ label: l.label, detail: pageName(pageOf(l.href)) ?? g.label, about: l.hint, href: l.href, view: true });
    l.subs?.forEach((x) => put({ label: x.label, detail: l.label, href: x.href, view: true }));
  }));
  return out;
})();
export const viewName = (path: string, search = "") => JUMP_ITEMS.find((i) => i.view && pageOf(i.href) === path && isOn(path, i.href, search))?.label;

// The name to keep an address under (favourites, recent pages): "Climate: Sea ice", or for one country, city or story its own heading.
export function pageLabel(path: string, search = ""): string {
  const page = pageName(path);
  if (!JUMP_ITEMS.some((i) => pageOf(i.href) === path)) return document.querySelector("main h1, h1")?.textContent?.trim() || page || path;
  const named = isView(search) || !PAGE_LINKS.some((l) => l.href === path); // a page on its first view goes by the page's name alone
  const view = named ? viewName(path, search) : undefined;
  return [page, view].filter((x, i, all) => x && all.indexOf(x) === i).join(": ");
}

// A menu's links, each with the views of its page that the menu does not have as links of their own: for All pages,
// and for the phone's menu when you search it. Where several links share a page (Forecasts), a view goes under its own heading.
// A page with a link of its own keeps its views there, even where another menu links to one of them (What comes before fighting).
export type MenuRow = NavLink & { views: { href: string; label: string; hint?: string }[] };
const WITH_LINK = new Set(PAGE_LINKS.map((l) => viewsPage(l.href)).filter(Boolean));
export function menuRows(links: NavLink[]): MenuRow[] {
  const inList = new Set(VIEW_ITEMS.map((v) => v.href)), linked = new Set(links.filter((l) => isView(l.href)).map((l) => l.href));
  const rows = links.map((l) => ({ ...l, views: (l.subs ?? []).filter((x) => !inList.has(x.href)) as MenuRow["views"] }));
  for (const v of VIEW_ITEMS.filter((x) => !linked.has(x.href))) {
    const same = rows.filter((r) => viewsPage(pageOf(r.href)) === v.page && !(isView(r.href) && WITH_LINK.has(v.page)));
    (same.filter((r) => r.col === v.group).at(-1) ?? same[0])?.views.push(v);
  }
  return rows;
}
export const headings = (links: NavLink[]) => [...new Set(links.map((l) => l.col ?? ""))];
