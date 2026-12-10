"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { pageEntity } from "@/components/AIHost";
import Search from "@/components/Search";
import { openAsk } from "@/lib/ai";
import { api } from "@/lib/api";
import { useDensity } from "@/lib/density";
import { freshProblems } from "@/components/Problems";
import { useSettings } from "@/lib/settings";
import { weekCount } from "@/lib/watches";

// The menu in five groups. Each group opens a short list; the group holding the page
// you are on is marked. The Map link always opens the map (the start page setting
// only decides what the app itself opens on).
export const GROUPS: { label: string; hint: string; links: { href: string; label: string; hint?: string }[] }[] = [
  { label: "Today", hint: "What is new: the Briefing, Discover, events and CrisisWatch", links: [
    { href: "/briefing", label: "Briefing", hint: "Everything new since the last refresh, in four lanes" },
    { href: "/discover", label: "Discover", hint: "Interesting finds in the data, and the news" },
    { href: "/events", label: "Events", hint: "Elections, coups, disasters and other dated events" },
    { href: "/stress", label: "Stress now", hint: "Every country scored 0-10 from fighting, unrest, outages, travel advice, news and CrisisWatch, with what jumped this week" },
    { href: "/crisiswatch", label: "CrisisWatch", hint: "Crisis Group's monthly ratings, on a map, with what was recorded each month" },
    { href: "/wars", label: "War trackers", hint: "Equipment lost (seen and claimed), the front line day by day and aid given" },
    { href: "/live", label: "Ships and planes", hint: "Every ship seen and the planes in view, as tables: kind, flag, size, where from and where to" },
    { href: "/sanctions", label: "Sanctions now", hint: "Who sanctions whom today, by target country and list (OpenSanctions); search a name" },
  ] },
  { label: "Explore", hint: "Maps, comparisons and topic pages", links: [
    { href: "/", label: "Map" },
    { href: "/shapes", label: "Map shapes", hint: "True size, the equal-area map, cartograms and totals told in countries" },
    { href: "/regions", label: "Regions inside a country", hint: "US states and counties, New Zealand's regions: a map and every figure, each with its rank" },
    { href: "/compare", label: "Compare" },
    { href: "/economy", label: "Economy now", hint: "Every country's latest economic figures side by side, month by month where published: growth, inflation, jobs, rates, trade, confidence" },
    { href: "/currencies", label: "Currencies", hint: "Every currency priced in the one you pick, with day, month and year changes, trade-weighted, cheap or dear, rate gap and the commodity it follows" },
    { href: "/scorecard", label: "Scorecard", hint: "Life in the countries you pick: health, health care, water, air, work and safety, coloured by rank, with the best starred" },
    { href: "/stories", label: "Stories", hint: "Short visual stories from your own figures: the fertility fall, electricity, exploding cities, the Arctic, NZ in numbers" },
    { href: "/learn", label: "Learn", hint: "Draw your guess, a quiz from your own figures, and guided tours round the app" },
    { href: "/topics", label: "Topics" },
    { href: "/religion", label: "Religion" },
    { href: "/languages", label: "Languages" },
    { href: "/disease", label: "Disease", hint: "Flu, COVID, RSV, measles: now against usual, seasons, outbreaks" },
    { href: "/crises", label: "Financial crises" },
    { href: "/long", label: "Long history", hint: "Empires, borders over time, people since 10,000 BC, the eight factors, the big cycle and debt cycles" },
    { href: "/inventions", label: "Inventions", hint: "Inventions over time in ten categories, how each spread and the changes seen around it" },
    { href: "/episodes", label: "Episodes", hint: "Big episodes from the Great Depression to the 2022 inflation: timeline, charts, who was hit, and does today look like it" },
    { href: "/indicators", label: "Indicators" },
    { href: "/sectors", label: "Sectors" },
    { href: "/storage", label: "Storage" },
    { href: "/climate", label: "Climate", hint: "Vital signs, climate zones now and ahead, storms, El Niño, nature lost and recovering" },
    { href: "/pollution", label: "Pollution", hint: "Air, water, the ocean, and pollution that crosses borders" },
    { href: "/transport", label: "Transport", hint: "Ports, chokepoints, airports, rivers, cables, pipelines and accidents" },
    { href: "/tourism", label: "Tourism", hint: "Visitors, what they spend, World Heritage sites" },
    { href: "/land", label: "Land", hint: "Land use since 1700, city outlines, trees, New Zealand land cover" },
    { href: "/spotting", label: "Satellite", hint: "What changed, seen from space: near places you watch, in the news, for a commodity; then and now pictures, change maps and your local AI" },
    { href: "/cities", label: "Cities" },
    { href: "/laws", label: "Laws" },
    { href: "/zones", label: "Beyond borders" },
    { href: "/space", label: "Solar system", hint: "Planets on any date, asteroids by what they are made of, and where spacecraft have flown" },
    { href: "/military", label: "Military strength", hint: "Troops, aircraft, tanks, ships and budgets side by side, with ranks (Global Firepower)" },
    { href: "/relationships", label: "Relationships" },
    { href: "/connections", label: "Connections", hint: "How everything joins up: areas of data that move together, and any figure, sector or page with its sources, forecasts, news and the places that use it" },
  ] },
  { label: "Predict", hint: "Your predictions, crowd forecasts, forecasts and what-if", links: [
    { href: "/outlook", label: "Outlook", hint: "Recession odds, this quarter's growth before the official figure, the release calendar and Wikipedia attention" },
    { href: "/predictions", label: "Predictions", hint: "Your log of calls, scored when they come due; base rates; the watchlist" },
    { href: "/crowd", label: "Crowd forecasts", hint: "Polymarket, Metaculus and Manifold questions by country, and ViEWS conflict forecasts" },
    { href: "/forecasts", label: "Forecasts", hint: "Population what-if, statistical forecasts, track records and the synthetic comparison" },
    { href: "/alike", label: "Countries like this one", hint: "The nearest countries on a set of figures, decade by decade, and countries that move alike" },
    { href: "/api-access", label: "API", hint: "Use the app's data from scripts, Python, Excel or an AI assistant" },
  ] },
  { label: "Mine", hint: "What you kept, looked at and asked", links: [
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
    { href: "/data", label: "Data status" },
    { href: "/web-sources", label: "Web sources", hint: "Sources read from web pages or saved from your own browser: read now, check, pages to save, moved pages" },
    { href: "/console", label: "Data console", hint: "Ask the warehouse questions in SQL, read-only (switched on in Settings)" },
    { href: "/settings", label: "Settings" },
  ] },
];

const isOn = (path: string, href: string) => (href === "/" ? path === "/" : path === href || path.startsWith(`${href}/`));

export default function Nav() {
  const path = usePathname();
  const router = useRouter();
  const s = useSettings();
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const bar = useRef<HTMLElement>(null);
  useEffect(() => setOpen(null), [path]);
  // How many things on the To do list need you, shown on the Data menu: asked again on a page change
  // at most once a minute (the list reads folders and the refresh log), and always on the To do page.
  const [todo, setTodo] = useState(0);
  const todoAt = useRef(0);
  useEffect(() => {
    if (path !== "/todo" && Date.now() - todoAt.current < 60_000) return;
    todoAt.current = Date.now();
    api.todo().then((d) => setTodo(d.count)).catch(() => {});
  }, [path]);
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
    <nav className="nav" ref={bar}>
      <Link href={s.start_page === "map" ? "/" : "/briefing"} className="brand">Worldmodel</Link>
      {GROUPS.map((g) => {
        const here = g.links.some((l) => isOn(path, l.href));
        return (
          <div key={g.label} className={`nav-group${open === g.label ? " open" : ""}`}>
            <button className={`nav-group-btn${here ? " active" : ""}`} aria-expanded={open === g.label} title={g.hint}
              onClick={() => setOpen(open === g.label ? null : g.label)}>
              {g.label}{g.label === "Data" && todo > 0 && <span className="badge" title={`${todo} things on the To do list`}>{todo}</span>}
              {g.label === "Data" && problem && (
                <span className="nav-alert" role="status"
                  title={`New refresh problem: ${problem.title}${problem.more ? ` and ${problem.more} more` : ""}. The app keeps the last good data; Data status lists them.`}
                  aria-label="New refresh problem: see Data status" />
              )}
              {" "}<span aria-hidden="true" className="caret">▾</span>
            </button>
            {open === g.label && (
              <div className="nav-menu" role="menu">
                {g.links.filter((l) => (l.href !== "/shapes" || s.map_true_size) && (l.href !== "/console" || s.data_console) && (l.href !== "/find" || s.find_data)).map((l) => (
                  <Link key={l.href} href={l.href} role="menuitem" className={isOn(path, l.href) ? "active" : ""} title={l.hint}>
                    {l.label}{l.href === "/todo" && todo > 0 && <span className="badge">{todo}</span>}
                    {l.href === "/spotting" && finds > 0 && <span className="badge" title={`${finds} new satellite finds this week worth a look`}>{finds}</span>}
                  </Link>
                ))}
              </div>
            )}
          </div>
        );
      })}
      <Link href="/" className={`nav-quick${path === "/" ? " active" : ""}`} title="The world map">Map</Link>
      <Link href="/briefing" className={`nav-quick${path === "/briefing" ? " active" : ""}`} title="Everything new since the last refresh">Briefing</Link>
      {/* The map page's own bar goes here in its compact look on a wide window. */}
      <div id="nav-page-slot" className="nav-slot" />
      <span className="spacer" />
      {s.ai_enabled && (
        <input className="nav-ask" type="search" value={q} placeholder="Ask AI…" aria-label="Ask the local AI"
          title="Ask the local AI anything; press Enter" onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") ask(); }} />
      )}
      <div style={{ width: 280 }}>
        <Search
          placeholder="Find a country, region or bloc"
          kinds={["entity"]}
          queries
          onPick={(hit) => router.push(`/entity/${hit.id}`)}
        />
      </div>
    </nav>
  );
}
