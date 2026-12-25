"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState, type CSSProperties } from "react";
import Address from "@/components/Address";
import { pageEntity } from "@/components/AIHost";
import FindBox from "@/components/FindBox";
import MineLists from "@/components/MineLists";
import { WidthButton } from "@/components/PageWidth";
import PhoneBar from "@/components/PhoneBar";
import { openAsk, toast } from "@/lib/ai";
import { api } from "@/lib/api";
import DensityPicker from "@/components/DensityPicker";
import { useDensity } from "@/lib/density";
import { freshProblems } from "@/components/Problems";
import { saveSettings, useSettings, useViewOnly } from "@/lib/settings";
import { useActivity } from "@/lib/activity";
import { weekCount } from "@/lib/watches";
import { GROUPS, groupsOn, headings, isOffered, isOn, pageLabel, type NavLink } from "@/lib/menu";
import { noteRecent } from "@/lib/recent";

// ☆ on the menu bar: keep this page, with everything in its address, under a name (Mine > Favourites, and the bar itself).
function FavouriteStar({ here }: { here: string }) {
  const s = useSettings();
  const [name, setName] = useState<string | null>(null);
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

// Your favourites beside Map and Briefing, as many as fit on the one line; the Mine menu lists them all.
function BarFavourites({ here }: { here: string }) {
  const favs = useSettings().favourites ?? [];
  const row = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = row.current;
    if (!el) return;
    // The style cuts off what falls to a second line. Hidden as well, so the Tab key does not stop on a link you cannot see.
    const watch = new ResizeObserver(() => {
      for (const a of el.querySelectorAll<HTMLElement>("a")) a.style.visibility = el.clientWidth < 60 || a.offsetTop > el.offsetTop + el.clientHeight / 2 ? "hidden" : "";
    });
    watch.observe(el);
    return () => watch.disconnect();
  }, [favs]);
  return (
    <div className="nav-favs" ref={row}>
      {favs.map((f) => <Link key={f.href} href={f.href} className={here === f.href ? "active" : ""} title={`${f.name} (your favourite)`}><span aria-hidden="true">★</span> {f.name}</Link>)}
    </div>
  );
}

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
  const s = useSettings();
  const viewOnly = useViewOnly();
  const [q, setQ] = useState("");
  // The open menu, and where its name sits on the bar (the panel opens under it, moved left where it would not fit).
  const [open, setOpen] = useState<{ label: string; at: number } | null>(null);
  const bar = useRef<HTMLElement>(null);
  useEffect(() => setOpen(null), [path]);
  const [search, setSearch] = useState("");
  const here = path + search;
  useEffect(() => {
    // after the page has drawn its heading
    const t = setTimeout(() => document.querySelector("[data-no-page]") || noteRecent(window.location.pathname + window.location.search, pageLabel(window.location.pathname, window.location.search)), 1500);
    return () => clearTimeout(t);
  }, [path]);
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
  // The bar's height, for what opens or sticks right under it.
  useEffect(() => {
    const watch = new ResizeObserver(() => { if (bar.current) document.documentElement.style.setProperty("--nav-h", `${bar.current.offsetHeight}px`); });
    if (bar.current) watch.observe(bar.current);
    return () => watch.disconnect();
  }, []);
  // A question not about any one chart: opens the Ask AI box and asks at once. On a country
  // page, the country goes with it so the answer can use what the app knows.
  const ask = () => {
    const question = q.trim();
    if (!question) return;
    openAsk({ title: document.querySelector("h1")?.textContent?.trim() || "a general question", parts: [], entity: pageEntity(), question, send: true });
    setQ("");
  };
  const marked = groupsOn(path, search);
  const item = (l: NavLink) => (
    <div key={l.href}>
      <Link href={l.href} className={isOn(path, l.href, search) && !l.subs?.some((x) => isOn(path, x.href, search)) ? "active" : ""} title={l.hint} onClick={() => setOpen(null)}>
        {l.label}{l.href === "/todo" && todo > 0 && <span className="badge">{todo}</span>}
        {l.href === "/spotting" && finds > 0 && <span className="badge" title={`${finds} new satellite finds this week worth a look`}>{finds}</span>}
      </Link>
      {l.subs && <div className="nav-subs">{l.subs.map((x) => (
        <Link key={x.href} href={x.href} className={isOn(path, x.href, search) ? "active" : ""} title={`${l.label}: ${x.label}`} onClick={() => setOpen(null)}>{x.label}</Link>))}</div>}
    </div>
  );
  return (
    <>
    <Address onChange={setSearch} />
    <nav className="nav" ref={bar}>
      <Link href={s.start_page === "map" ? "/" : "/briefing"} className="brand">Worldmodel</Link>
      {GROUPS.map((g) => {
        const isOpen = open?.label === g.label;
        const shown = g.links.filter((l) => isOffered(l.href, s, viewOnly));
        const cols = headings(shown);
        return (
          <div key={g.label} className={`nav-group${isOpen ? " open" : ""}`}>
            <button className={`nav-group-btn${marked.includes(g.label) ? " active" : ""}`} aria-expanded={isOpen} title={g.hint}
              onClick={(e) => setOpen(isOpen ? null : { label: g.label, at: e.currentTarget.offsetLeft })}>
              {g.label}{g.label === "Data" && todo > 0 && <span className="badge" title={badge === "all" ? `${todo} things on the To do list` : `${todo} new on the To do list since you last opened it`}>{todo}</span>}
              {g.label === "Data" && problem && (
                <span className="nav-alert" role="status"
                  title={`New refresh problem: ${problem.title}${problem.more ? ` and ${problem.more} more` : ""}. The app keeps the last good data; Data status lists them.`}
                  aria-label="New refresh problem: see Data status" />
              )}
              {" "}<span aria-hidden="true" className="caret">▾</span>
            </button>
            {isOpen && (
              <div className="nav-menu" role="group" aria-label={g.label} style={{ "--at": `${open.at}px`, "--n": cols.length } as CSSProperties}>
                {g.label === "Mine" && <MineLists here={here} onOpen={() => setOpen(null)} />}
                {cols.map((c) => <div key={c} className="nav-col"><div className="nav-col-head">{c}</div>{shown.filter((l) => (l.col ?? "") === c).map(item)}</div>)}
                {g.label !== "Explore" && <Link href="/pages" className="nav-all" onClick={() => setOpen(null)}>All pages →</Link>}
              </div>
            )}
          </div>
        );
      })}
      <Link href="/" className={`nav-quick${path === "/" ? " active" : ""}`} title="The world map">Map</Link>
      <Link href="/briefing" className={`nav-quick${path === "/briefing" ? " active" : ""}`} title="Everything new since the last refresh">Briefing</Link>
      {/* Left of everything that changes with the toolbar size, so the switch never moves. */}
      {path === "/" && <DensityPicker />}
      {/* The map page's own bar goes here in its compact look on a wide window. */}
      <div id="nav-page-slot" className="nav-slot" />
      {s.nav_favourites !== false && (s.favourites ?? []).length > 0 ? <BarFavourites here={here} /> : <span className="spacer" />}
      {viewOnly ? <span className="nav-viewonly" title="This app is shared read-only with other computers on the network. Changes can be made on the computer it runs on.">View only</span>
        : <FavouriteStar key={path} here={here} />}
      <WidthButton path={path} />
      {s.ai_enabled && (
        <input className="nav-ask" type="search" value={q} placeholder="Ask AI…" aria-label="Ask the local AI"
          title="Ask the local AI anything; press Enter" onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") ask(); }} />
      )}
      <FindBox />
    </nav>
    <PhoneBar path={path} search={search} viewOnly={viewOnly} />
    </>
  );
}
