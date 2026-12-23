// The menu, and the names every page and view goes by: one place for the menu bar, the phone menu, All pages and the search.
import type { Settings } from "@/lib/api";
import { SIDE_VIEW_ITEMS } from "@/lib/views";

// The menu in five groups. Each group opens a short list (Explore opens as a panel in columns);
// the group holding the page you are on is marked. Mine also lists your favourites and recent pages.
// The Map link always opens the map (the start page setting only decides what the app itself opens on).
// subs: a few of the page's own views, shown as small links under it so you can go straight there.
export type NavLink = { href: string; label: string; hint?: string; col?: string; subs?: { href: string; label: string }[] };
export const GROUPS: { label: string; hint: string; links: NavLink[] }[] = [
  { label: "Today", hint: "What is new: the Briefing, Discover, events and CrisisWatch", links: [
    { href: "/briefing", label: "Briefing", hint: "Everything new since the last refresh, in four lanes" },
    { href: "/records", label: "Records", hint: "New highs and lows: the highest or lowest since the figures began, or in 10 years, for your key countries or everywhere" },
    { href: "/discover", label: "Discover", hint: "Interesting finds in the data, and the news" },
    { href: "/events", label: "Events", hint: "Elections, coups, disasters and other dated events" },
    { href: "/stress", label: "Stress now", hint: "Every country scored 0-10 from fighting, unrest, outages, travel advice, news and CrisisWatch, with what jumped this week" },
    { href: "/crisiswatch", label: "CrisisWatch", hint: "Crisis Group's monthly ratings, on a map, with what was recorded each month" },
    { href: "/wars", label: "Wars", hint: "Every current war: sides and backers, deaths, where the fighting is and which way it is heading; plus war trackers" },
    { href: "/live", label: "Ships and planes", hint: "Every ship seen and the planes in view, as tables: kind, flag, size, where from and where to" },
    { href: "/cameras", label: "Cameras", hint: "The camera wall: the public cameras you picked on the map, side by side with their latest pictures" },
    { href: "/sanctions", label: "Sanctions now", hint: "Who sanctions whom today, by target country and list (OpenSanctions); search a name" },
    { href: "/screen", label: "Screen mode", hint: "The whole window, turning through what is new, your boards, records and a map: for a spare screen" },
  ] },
  { label: "Explore", hint: "Maps, comparisons and topic pages", links: [
    { href: "/", label: "Map", col: "Places" },
    { href: "/area", label: "Draw an area", hint: "Draw a circle, box or shape and see the people, places, crops and animals inside it", col: "Places" },
    { href: "/shapes", label: "Map shapes", hint: "True size, the equal-area map, cartograms and totals told in countries", col: "Places" },
    { href: "/regions", label: "Regions inside a country", hint: "US states and counties, New Zealand's regions: a map and every figure, each with its rank", col: "Places" },
    { href: "/compare", label: "Compare", col: "Places" },
    { href: "/cities", label: "Cities", col: "Places", subs: [{ href: "/prices", label: "Compare prices" }] },
    { href: "/alike", label: "Countries like this one", hint: "The nearest countries on a set of figures, decade by decade, and countries that move alike", col: "Places" },
    { href: "/scorecard", label: "Scorecard", hint: "Life in the countries you pick: health, health care, water, air, work and safety, coloured by rank, with the best starred", col: "Places" },
    { href: "/transport", label: "Transport", hint: "Ports, chokepoints, airports, rivers, cables, pipelines and accidents", col: "Places", subs: [{ href: "/transport?tab=sea", label: "Sea" }, { href: "/transport?tab=air", label: "Air" }, { href: "/transport?tab=rail", label: "Rail" }, { href: "/transport?tab=networks", label: "Cables and pipelines" }] },
    { href: "/zones", label: "Beyond borders", col: "Places" },
    { href: "/economy", label: "Economy", hint: "The economy hub: the world economy now, every country's latest figures side by side, a full economy page per country and a board per figure", col: "Money", subs: [{ href: "/economy?tab=banks", label: "Central banks" }, { href: "/economy?tab=trade", label: "Trade" }, { href: "/economy?tab=cycles", label: "Cycles" }] },
    { href: "/currencies", label: "Currencies", hint: "Every currency priced in the one you pick, with day, month and year changes, trade-weighted, cheap or dear, rate gap and the commodity it follows", col: "Money" },
    { href: "/sectors", label: "Sectors", col: "Money", subs: [{ href: "/sectors?tab=prices", label: "Commodity prices" }, { href: "/sectors?tab=leaders", label: "Who leads" }, { href: "/sectors?tab=mines", label: "Mines" }] },
    { href: "/storage", label: "Storage", col: "Money" },
    { href: "/crises", label: "Financial crises", col: "Money" },
    { href: "/shocks", label: "Big shocks", hint: "Oil embargoes, crashes, wars and pandemics on long timelines with notes, and lined up side by side to compare", col: "Money" },
    { href: "/episodes", label: "Episodes", hint: "Big episodes from the Great Depression to the 2022 inflation: timeline, charts, who was hit, and does today look like it", col: "Money" },
    { href: "/religion", label: "Religion", col: "People and power" },
    { href: "/languages", label: "Languages", col: "People and power" },
    { href: "/disease", label: "Disease", hint: "Flu, COVID, RSV, measles: now against usual, seasons, outbreaks", col: "People and power" },
    { href: "/laws", label: "Laws", col: "People and power" },
    { href: "/tourism", label: "Tourism", hint: "Visitors, what they spend, World Heritage sites", col: "People and power" },
    { href: "/military", label: "Military strength", hint: "Troops, aircraft, tanks, ships and budgets side by side, with ranks (Global Firepower)", col: "People and power" },
    { href: "/relationships", label: "Relationships", col: "People and power" },
    { href: "/groups", label: "Alliances and blocs", hint: "Every alliance, union and bloc: kind, members, observers, partners and candidates, and its share of the world", col: "People and power" },
    { href: "/flows", label: "Flows", hint: "Arcs between countries: migrants, refugees, tourists, arms, electricity, sanctions and NZ trade", col: "People and power" },
    { href: "/climate", label: "Climate", hint: "Vital signs, climate zones now and ahead, storms, El Niño, nature lost and recovering", col: "Planet", subs: [{ href: "/climate?tab=weather", label: "Weather by month" }, { href: "/climate?tab=ice", label: "Sea ice" }, { href: "/climate?tab=storms", label: "Storms and alerts" }] },
    { href: "/pollution", label: "Pollution", hint: "Air, water, the ocean, and pollution that crosses borders", col: "Planet" },
    { href: "/land", label: "Land", hint: "Land use since 1700, city outlines, trees, New Zealand land cover", col: "Planet", subs: [{ href: "/land?tab=crops", label: "Top crops" }, { href: "/land?tab=maps", label: "Land cover maps" }, { href: "/land?tab=trees", label: "Trees" }, { href: "/land?tab=nz", label: "New Zealand" }] },
    { href: "/spotting", label: "Satellite", hint: "What changed, seen from space: near places you watch, in the news, for a commodity; then and now pictures, change maps and your local AI", col: "Planet", subs: [{ href: "/spotting?tab=home", label: "What changed?" }, { href: "/spotting?tab=zones", label: "My zones" }, { href: "/spotting?tab=lights", label: "Night lights" }, { href: "/spotting?tab=shipyards", label: "Shipyards" }, { href: "/spotting?tab=thennow", label: "Then and now" }] },
    { href: "/space", label: "Solar system", hint: "Planets on any date, asteroids by what they are made of, and where spacecraft have flown", col: "Planet" },
    { href: "/long", label: "Long history", hint: "Empires, borders over time, people since 10,000 BC, the eight factors, the big cycle and debt cycles", col: "The past" },
    { href: "/inventions", label: "Inventions", hint: "Inventions over time in ten categories, how each spread and the changes seen around it", col: "The past" },
    { href: "/stories", label: "Stories", hint: "Short visual stories from your own figures: the fertility fall, electricity, exploding cities, the Arctic, NZ in numbers", col: "The past" },
    { href: "/learn", label: "Learn", hint: "Draw your guess, a quiz from your own figures, and guided tours round the app", col: "The past" },
    { href: "/topics", label: "Topics", col: "All the data" },
    { href: "/indicators", label: "Indicators", col: "All the data" },
    { href: "/connections", label: "Connections", hint: "How everything joins up: areas of data that move together, and any figure, sector or page with its sources, forecasts, news and the places that use it", col: "All the data" },
    { href: "/pages", label: "All pages", hint: "Every page in the app, grouped, with a filter box", col: "All the data" },
  ] },
  { label: "Predict", hint: "Forecasts: what is coming up, how past calls went, the crowd, the outlook and what-if", links: [
    { href: "/predictions?tab=coming", label: "Coming up", hint: "What the app, the crowd and you expect next: the next 48 hours, week, month and year", col: "Forecasts",
      subs: [{ href: "/predictions?tab=disagree", label: "Where they disagree" }, { href: "/predictions?tab=watchlist", label: "Watchlist" }] },
    { href: "/predictions?tab=back", label: "Look back", hint: "Every call kept with its reasons, what happened, right or wrong", col: "Forecasts" },
    { href: "/predictions?tab=record", label: "Track record", hint: "How each forecast model has done against a plain guess", col: "Forecasts",
      subs: [{ href: "/predictions?tab=base", label: "Base rates" }] },
    { href: "/crowd", label: "Crowd forecasts", hint: "Polymarket, Metaculus and Manifold questions by country, and ViEWS conflict forecasts", col: "Forecasts",
      subs: [{ href: "/crowd?tab=pundits", label: "Pundits" }, { href: "/crowd?tab=conflict", label: "Conflict forecasts" }] },
    { href: "/outlook", label: "Outlook", hint: "Recession odds, this quarter's growth before the official figure, the release calendar and Wikipedia attention", col: "Forecasts",
      subs: [{ href: "/outlook?tab=trouble", label: "Trouble ahead" }, { href: "/outlook?tab=recession", label: "Recession odds" }, { href: "/outlook?tab=nowcasts", label: "Nowcasts" }, { href: "/outlook?tab=calendar", label: "Release calendar" }] },
    { href: "/forecasts", label: "What-if and statistical forecasts", hint: "Population what-if, statistical forecasts, track records and the synthetic comparison", col: "Forecasts" },
    { href: "/predictions?tab=ai", label: "AI forecaster", hint: "Your local AI's own forecasts, with a second model checking each one", col: "Forecasts" },
    { href: "/predictions?tab=log", label: "Your calls", hint: "Your log of calls, base rates and the watchlist", col: "Forecasts" },
    { href: "/wars?tab=pressures", label: "What comes before fighting", hint: "Drought and other pressures that come before fighting: map, watch list and how well they have foretold it", col: "Also looking ahead" },
    { href: "/inventions?tab=next", label: "Inventions coming next", hint: "Inventions expected in the coming years and how sure the forecasts are", col: "Also looking ahead" },
  ] },
  { label: "Mine", hint: "Your favourites, recent pages, and what you kept, looked at and asked", links: [
    { href: "/boards", label: "Boards", hint: "Pages of your own: live charts, figures, countries and pictures pinned from anywhere" },
    { href: "/notes", label: "Notes", hint: "Your notes on chart points, dates, countries and map spots" },
    { href: "/highlights", label: "Highlights" },
    { href: "/history", label: "History" },
    { href: "/ai", label: "AI notes" },
  ] },
  { label: "Data", hint: "Sources, what is loaded, and settings", links: [
    { href: "/todo", label: "To do", hint: "Files to save, sources failing, keys and forms: what the data needs from you" },
    { href: "/query", label: "Query", hint: "Ask across the data in plain words: power plants in three countries above 500 MW, countries over a GDP, things inside a drawn area" },
    { href: "/find", label: "Find data", hint: "Search open data portals worldwide (Dateno) for topics the app does not hold yet" },
    { href: "/guide", label: "Source guide", hint: "Every source: what we get, the columns and their units, example rows, and how its API works" },
    { href: "/sources", label: "Sources compared", hint: "Where two sources publish the same figure, how far apart they are" },
    { href: "/glossary", label: "Glossary", hint: "The terms the charts use" },
    { href: "/research", label: "Research library", hint: "Every study the research notes cite: what it found, where the app uses it, and whether it agrees" },
    { href: "/data", label: "Data status" },
    { href: "/web-sources", label: "Web sources", hint: "Sources read from web pages or saved from your own browser: read now, check, pages to save, moved pages" },
    { href: "/console", label: "Data console", hint: "Ask the warehouse questions in SQL, read-only (switched on in Settings)" },
    { href: "/api-access", label: "API", hint: "Use the app's data from scripts, Python, Excel or an AI assistant" },
    { href: "/selfcheck", label: "Self check", hint: "Check every page, map layer, API call and collector in one go" },
    { href: "/speed", label: "Speed", hint: "The slowest pages, API calls and map layers on this PC, why, and where the time goes" },
    { href: "/settings", label: "Settings" },
  ] },
];

// Every page, every direct link under a page, and every view of the pages with a side list, for the
// search boxes (the menu bar's box and Ctrl+K): "Night lights" finds Satellite › Industry and farming.
export type JumpItem = { label: string; detail: string; href: string; view: boolean };
export const JUMP_ITEMS: JumpItem[] = (() => {
  const seen = new Set<string>();
  const out: JumpItem[] = [];
  const put = (i: JumpItem) => { if (!seen.has(i.href)) { seen.add(i.href); out.push(i); } };
  GROUPS.forEach((g) => g.links.forEach((l) => put({ label: l.label, detail: l.hint ?? g.label, href: l.href, view: false })));
  SIDE_VIEW_ITEMS.forEach((v) => put({ ...v, view: true }));
  GROUPS.forEach((g) => g.links.forEach((l) => l.subs?.forEach((x) => put({ label: x.label, detail: l.label, href: x.href, view: true }))));
  return out;
})();

// Pages that only change things, left out of the menus for view-only visitors.
const CHANGES = new Set(["/settings", "/console", "/api-access", "/todo", "/web-sources", "/selfcheck"]);
// Whether a page is offered at all: some are switched on in Settings, and view-only visitors do not see the ones that change things.
export const isOffered = (href: string, s: Settings, viewOnly: boolean) => {
  const page = href.split("?")[0];
  return !(page === "/shapes" && !s.map_true_size) && !(page === "/console" && !s.data_console) && !(page === "/find" && !s.find_data) && !(viewOnly && CHANGES.has(page));
};

// Whether an address is the page (or the view, when the address names one) you are on.
export const isOn = (path: string, href: string, search = "") => {
  const [base, query] = href.split("?");
  const onPath = base === "/" ? path === "/" : path === base || path.startsWith(`${base}/`);
  if (!onPath || !query) return onPath;
  const want = new URLSearchParams(query), have = new URLSearchParams(search);
  return [...want.entries()].every(([k, v]) => (have.get(k) ?? (k === "tab" && v === "coming" ? "coming" : null)) === v);
};

// The menu's name for a page, and the name of the view open on it (none on a page's first view).
export const menuLabel = (path: string, search = "") => GROUPS.flatMap((g) => g.links).find((l) => isOn(path, l.href, search))?.label;
export const viewName = (path: string, search = "") => JUMP_ITEMS.find((i) => i.view && i.href.split("?")[0] === path && isOn(path, i.href, search))?.label;

// The name a page goes by: its menu label, else its heading.
export function pageLabel(path: string, search = ""): string {
  const label = menuLabel(path, search);
  const h1 = typeof document !== "undefined" ? document.querySelector("main h1, h1")?.textContent?.trim() : "";
  return (path.startsWith("/entity/") || !label ? h1 : label) || label || path;
}
