"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Fragment, useEffect, useRef, useState } from "react";
import { pageEntity } from "@/components/AIHost";
import Search from "@/components/Search";
import { WidthButton } from "@/components/PageWidth";
import { openAsk, toast } from "@/lib/ai";
import { api } from "@/lib/api";
import { useDensity } from "@/lib/density";
import { freshProblems } from "@/components/Problems";
import { saveSettings, useSettings, useViewOnly } from "@/lib/settings";
import { useActivity } from "@/lib/activity";
import { weekCount } from "@/lib/watches";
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

const isOn = (path: string, href: string, search = "") => {
  const [base, query] = href.split("?");
  const onPath = base === "/" ? path === "/" : path === base || path.startsWith(`${base}/`);
  if (!onPath || !query) return onPath;
  const want = new URLSearchParams(query), have = new URLSearchParams(search);
  return [...want.entries()].every(([k, v]) => (have.get(k) ?? (k === "tab" && v === "coming" ? "coming" : null)) === v);
};

// The last pages opened, kept in this browser (Mine > Recent).
const RECENT = "worldmodel-recent-pages";
type Recent = { href: string; label: string; at: number };
export function readRecent(): Recent[] {
  try { return JSON.parse(localStorage.getItem(RECENT) || "[]"); } catch { return []; }
}
function noteRecent(href: string, label: string) {
  const list = [{ href, label, at: Date.now() }, ...readRecent().filter((r) => r.href !== href)].slice(0, 8);
  try { localStorage.setItem(RECENT, JSON.stringify(list)); } catch { /* private window */ }
}
export const ago = (t: number) => {
  const m = Math.round((Date.now() - t) / 60000);
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 24 * 60 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`;
};
// The name a page goes by: its menu label, else its heading.
export function pageLabel(path: string, search = ""): string {
  const link = GROUPS.flatMap((g) => g.links).find((l) => isOn(path, l.href, search) && (l.href !== "/" || path === "/"));
  const h1 = typeof document !== "undefined" ? document.querySelector("main h1, h1")?.textContent?.trim() : "";
  return (path.startsWith("/entity/") || !link ? h1 : link.label) || link?.label || path;
}

// ☆ on the menu bar: keep this page, with everything in its address, under a name (Mine > Favourites).
function FavouriteStar({ path }: { path: string }) {
  const s = useSettings();
  const [here, setHere] = useState("");
  const [name, setName] = useState<string | null>(null);
  useEffect(() => setHere(path + window.location.search), [path]);
  useEffect(() => {
    const t = setInterval(() => setHere(window.location.pathname + window.location.search), 1500); // pages change their address as you pick
    return () => clearInterval(t);
  }, []);
  const favs = s.favourites ?? [];
  const on = favs.find((f) => f.href === here);
  const toggle = () => {
    if (on) {
      saveSettings({ favourites: favs.filter((f) => f.href !== here) }).then(() => toast(`Taken out of favourites: ${on.name}`));
    } else setName(pageLabel(window.location.pathname, window.location.search));
  };
  const add = () => {
    const n = (name ?? "").trim() || here;
    saveSettings({ favourites: [...favs, { name: n, href: here }] }).then(() => toast(`In Mine > Favourites: ${n}`));
    setName(null);
  };
  return (
    <span className="fav-star-wrap">
      <button className={`fav-star${on ? " on" : ""}`} onClick={toggle} aria-pressed={!!on}
        title={on ? `In your favourites as "${on.name}"; press to take it out` : "Add this page, as it is now, to your favourites (Mine menu)"}>
        {on ? "★" : "☆"}
      </button>
      {name !== null && (
        <div className="fav-pop" role="dialog" aria-label="Add to favourites">
          <b>Add to favourites</b>
          <label className="small">Name <input autoFocus value={name} maxLength={80} onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") add(); if (e.key === "Escape") setName(null); }} /></label>
          <div><button className="primary" onClick={add}>Add</button> <button onClick={() => setName(null)}>Cancel</button></div>
        </div>
      )}
    </span>
  );
}

// Pages that only change things, left out of the menus for view-only visitors.
const CHANGES = new Set(["/settings", "/console", "/api-access", "/todo", "/web-sources", "/selfcheck"]);

const SEEN_TODO = "worldmodel-todo-seen";

function readSeenTodo(): Set<string> {
  try { return new Set(JSON.parse(localStorage.getItem(SEEN_TODO) || "[]") as string[]); } catch { return new Set(); }
}

function writeSeenTodo(keys: string[]): void {
  try { localStorage.setItem(SEEN_TODO, JSON.stringify(keys)); } catch { /* private window: the badge just shows again */ }
}

export default function Nav() {
  useActivity(); // background work waits while you use the app (quiet.py)
  const path = usePathname();
  const router = useRouter();
  const s = useSettings();
  const viewOnly = useViewOnly();
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const bar = useRef<HTMLElement>(null);
  useEffect(() => setOpen(null), [path]);
  const [search, setSearch] = useState("");
  const [recent, setRecent] = useState<Recent[]>([]);
  useEffect(() => {
    setSearch(window.location.search);
    // after the page has drawn its heading
    const t = setTimeout(() => noteRecent(window.location.pathname + window.location.search, pageLabel(window.location.pathname, window.location.search)), 1500);
    return () => clearTimeout(t);
  }, [path]);
  useEffect(() => { if (open) setSearch(window.location.search); if (open === "Mine") setRecent(readRecent()); }, [open]); // pages change their own address as you pick
  // The number on the Data menu (Settings > todo_badge): by default only To do items that came up since you
  // last opened the To do page, so a long-standing list does not sit there on every page. The keys come from a
  // kept list (never makes a page wait), asked again on a page change at most once a minute, and always on To do,
  // which also marks every item there as seen.
  const [todo, setTodo] = useState(0);
  const todoAt = useRef(0);
  const badge = s.todo_badge ?? "new";
  useEffect(() => {
    if (badge === "off") { setTodo(0); return; }
    if (path !== "/todo" && Date.now() - todoAt.current < 60_000) return;
    todoAt.current = Date.now();
    api.todoKeys().then((d) => {
      if (!d.keys) return;
      if (path === "/todo") writeSeenTodo(d.keys);
      const seen = readSeenTodo();
      setTodo(badge === "all" ? d.keys.length : d.keys.filter((k) => !seen.has(k)).length);
    }).catch(() => {});
  }, [path, badge]);
  // New satellite finds this week that pass your quiet rules, as a small number on Spotting (asked once a session).
  const [finds, setFinds] = useState(0);
  useEffect(() => { if ((s.worth_a_look_count ?? 5) > 0) weekCount().then((d) => setFinds(d.count)).catch(() => {}); else setFinds(0); }, [s.worth_a_look_count]);
  // On the compact map page a new refresh problem shows once as a notice, then as a dot on Data.
  const density = useDensity();
  const folded = path === "/" && density === "compact" && s.problem_banner;
  const [problem, setProblem] = useState<{ title: string; more: number } | null>(null);
  useEffect(() => {
    if (!folded) { setProblem(null); return; }
    freshProblems().then((f) => setProblem(f.length ? { title: f[0].title, more: f.length - 1 } : null)).catch(() => setProblem(null));
  }, [path, folded]);
  useEffect(() => {
    const close = (e: MouseEvent) => { if (bar.current && !bar.current.contains(e.target as Node)) setOpen(null); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(null); };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", esc); };
  }, []);
  // A question not about any one chart: opens the Ask AI box and asks at once. On a country
  // page, the country goes with it so the answer can use what the app knows.
  const ask = () => {
    const question = q.trim();
    if (!question) return;
    openAsk({ title: document.querySelector("h1")?.textContent?.trim() || "a general question", parts: [], entity: pageEntity(), question, send: true });
    setQ("");
  };
  return (
    <>
    <nav className="nav" ref={bar}>
      <Link href={s.start_page === "map" ? "/" : "/briefing"} className="brand">Worldmodel</Link>
      {GROUPS.map((g) => {
        const here = g.links.some((l) => isOn(path, l.href, search) || !!l.subs?.some((x) => isOn(path, x.href, search)));
        return (
          <div key={g.label} className={`nav-group${open === g.label ? " open" : ""}`}>
            <button className={`nav-group-btn${here ? " active" : ""}`} aria-expanded={open === g.label} title={g.hint}
              onClick={() => setOpen(open === g.label ? null : g.label)}>
              {g.label}{g.label === "Data" && todo > 0 && <span className="badge" title={badge === "all" ? `${todo} things on the To do list` : `${todo} new on the To do list since you last opened it`}>{todo}</span>}
              {g.label === "Data" && problem && (
                <span className="nav-alert" role="status"
                  title={`New refresh problem: ${problem.title}${problem.more ? ` and ${problem.more} more` : ""}. The app keeps the last good data; Data status lists them.`}
                  aria-label="New refresh problem: see Data status" />
              )}
              {" "}<span aria-hidden="true" className="caret">▾</span>
            </button>
            {open === g.label && (() => {
              const shown = g.links.filter((l) => (l.href !== "/shapes" || s.map_true_size) && (l.href !== "/console" || s.data_console) && (l.href !== "/find" || s.find_data) && !(viewOnly && CHANGES.has(l.href)));
              const item = (l: NavLink) => (
                <Fragment key={l.href}>
                  <Link href={l.href} role="menuitem" className={isOn(path, l.href, search) && !l.subs?.some((x) => isOn(path, x.href, search)) ? "active" : ""} title={l.hint} onClick={() => setOpen(null)}>
                    {l.label}{l.href === "/todo" && todo > 0 && <span className="badge">{todo}</span>}
                    {l.href === "/spotting" && finds > 0 && <span className="badge" title={`${finds} new satellite finds this week worth a look`}>{finds}</span>}
                  </Link>
                  {l.subs && <div className="nav-subs">{l.subs.map((x) => (
                    <Link key={x.href} href={x.href} role="menuitem" className={isOn(path, x.href, search) ? "active" : ""} title={`${l.label}: ${x.label}`} onClick={() => setOpen(null)}>{x.label}</Link>))}</div>}
                </Fragment>
              );
              const cols = [...new Set(shown.map((l) => l.col).filter(Boolean))] as string[];
              const favs = s.favourites ?? [];
              return (
                <div className={`nav-menu${cols.length ? ` nav-panel cols-${cols.length}` : ""}`} role="menu">
                  {cols.length ? cols.map((c) => (
                    <div key={c} className="nav-col"><div className="nav-col-head">{c}</div>{shown.filter((l) => l.col === c).map(item)}</div>
                  )) : <>
                    {g.label === "Mine" && <>
                      <div className="nav-col-head">Favourites</div>
                      {favs.length ? favs.map((f) => <Link key={f.href} href={f.href} role="menuitem" className={path + search === f.href ? "active" : ""} title={f.href}>★ {f.name}</Link>)
                        : <span className="nav-empty">Press ☆ on the menu bar to keep a page here</span>}
                      {recent.length > 0 && <div className="nav-col-head">Recent</div>}
                      {recent.map((r) => <Link key={r.href} href={r.href} role="menuitem" title={r.href}>{r.label} <span className="muted small">· {ago(r.at)}</span></Link>)}
                      <div className="nav-col-head">Kept</div>
                    </>}
                    {shown.map(item)}
                  </>}
                  {g.label !== "Explore" && <Link href="/pages" role="menuitem" className="nav-all">All pages →</Link>}
                </div>
              );
            })()}
          </div>
        );
      })}
      <Link href="/" className={`nav-quick${path === "/" ? " active" : ""}`} title="The world map">Map</Link>
      <Link href="/briefing" className={`nav-quick${path === "/briefing" ? " active" : ""}`} title="Everything new since the last refresh">Briefing</Link>
      {/* The map page's own bar goes here in its compact look on a wide window. */}
      <div id="nav-page-slot" className="nav-slot" />
      <span className="spacer" />
      {viewOnly ? <span className="nav-viewonly" title="This app is shared read-only with other computers on the network. Changes can be made on the computer it runs on.">View only</span>
        : <FavouriteStar path={path} />}
      <WidthButton path={path} />
      {s.ai_enabled && (
        <input className="nav-ask" type="search" value={q} placeholder="Ask AI…" aria-label="Ask the local AI"
          title="Ask the local AI anything; press Enter" onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") ask(); }} />
      )}
      <div style={{ width: 280 }}>
        <Search
          placeholder="Find a country, bloc or page"
          kinds={["entity"]}
          queries
          jumps={JUMP_ITEMS}
          onPick={(hit) => router.push(`/entity/${hit.id}`)}
        />
      </div>
    </nav>
    <PhoneBar path={path} search={search} viewOnly={viewOnly} />
    </>
  );
}

// On a phone (narrow screens) the menu groups give way to a bar along the bottom:
// Today, Map, Search, Mine and Menu, the last two opening a full-screen list.
function PhoneBar({ path, search, viewOnly }: { path: string; search: string; viewOnly: boolean }) {
  const s = useSettings();
  const [sheet, setSheet] = useState<"mine" | "menu" | null>(null);
  const [recent, setRecent] = useState<Recent[]>([]);
  useEffect(() => setSheet(null), [path]);
  useEffect(() => { if (sheet === "mine") setRecent(readRecent()); }, [sheet]);
  const link = (l: NavLink) => (
    <Fragment key={l.href}>
      <Link href={l.href} className={isOn(path, l.href, search) ? "active" : ""}>{l.label}</Link>
      {l.subs && <div className="nav-subs">{l.subs.map((x) => <Link key={x.href} href={x.href} className={isOn(path, x.href, search) ? "active" : ""}>{x.label}</Link>)}</div>}
    </Fragment>
  );
  const mine = GROUPS.find((g) => g.label === "Mine")?.links ?? [];
  return (
    <>
      {sheet && (
        <div className="phone-sheet" role="dialog" aria-label={sheet === "mine" ? "Mine" : "Menu"}>
          <div className="phone-sheet-head"><b>{sheet === "mine" ? "Mine" : "All pages"}</b>
            <button className="link-btn" onClick={() => setSheet(null)} aria-label="Close">Close ✕</button></div>
          {sheet === "mine" ? <>
            <div className="nav-col-head">Favourites</div>
            {(s.favourites ?? []).length ? (s.favourites ?? []).map((f) => <Link key={f.href} href={f.href}>★ {f.name}</Link>)
              : <span className="nav-empty">Press ☆ on a page to keep it here (on a wider screen)</span>}
            {recent.length > 0 && <div className="nav-col-head">Recent</div>}
            {recent.map((r) => <Link key={r.href} href={r.href}>{r.label} <span className="muted small">· {ago(r.at)}</span></Link>)}
            <div className="nav-col-head">Kept</div>
            {mine.map(link)}
          </> : GROUPS.map((g) => (
            <div key={g.label}>
              <div className="nav-col-head">{g.label}</div>
              {g.links.filter((l) => (l.href !== "/console" || s.data_console) && !(viewOnly && CHANGES.has(l.href))).map(link)}
            </div>
          ))}
        </div>
      )}
      <nav className="phone-bar" aria-label="Phone menu">
        <Link href="/briefing" className={path === "/briefing" ? "active" : ""}><span aria-hidden="true">☀</span>Today</Link>
        <Link href="/" className={path === "/" ? "active" : ""}><span aria-hidden="true">◍</span>Map</Link>
        <button onClick={() => window.dispatchEvent(new Event("worldmodel-search"))}><span aria-hidden="true">⌕</span>Search</button>
        <button className={sheet === "mine" ? "active" : ""} onClick={() => setSheet(sheet === "mine" ? null : "mine")}><span aria-hidden="true">★</span>Mine</button>
        <button className={sheet === "menu" ? "active" : ""} onClick={() => setSheet(sheet === "menu" ? null : "menu")}><span aria-hidden="true">☰</span>Menu</button>
      </nav>
    </>
  );
}

