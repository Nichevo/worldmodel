"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Fragment, useEffect, useRef, useState } from "react";
import { pageEntity } from "@/components/AIHost";
import FindBox from "@/components/FindBox";
import { WidthButton } from "@/components/PageWidth";
import { openAsk, toast } from "@/lib/ai";
import { api } from "@/lib/api";
import { useDensity } from "@/lib/density";
import { freshProblems } from "@/components/Problems";
import { saveSettings, useSettings, useViewOnly } from "@/lib/settings";
import { useActivity } from "@/lib/activity";
import { weekCount } from "@/lib/watches";
import { GROUPS, isOffered, isOn, pageLabel, type NavLink } from "@/lib/menu";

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
              const shown = g.links.filter((l) => isOffered(l.href, s, viewOnly));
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
      <FindBox />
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
              {g.links.filter((l) => isOffered(l.href, s, viewOnly)).map(link)}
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

