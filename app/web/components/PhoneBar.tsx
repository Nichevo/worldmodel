"use client";

import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import MineLists from "@/components/MineLists";
import { GROUPS, groupsOn, headings, isOffered, isOn, menuRows, pageName, type NavLink } from "@/lib/menu";
import { useSettings } from "@/lib/settings";

type Here = { path: string; search: string };

const Icon = ({ children }: { children: ReactNode }) => (
  <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">{children}</svg>
);
const SUN = <Icon><path d="M12 8a4 4 0 1 0 0 8a4 4 0 0 0 0-8M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M19.1 4.9l-1.4 1.4M6.3 17.7l-1.4 1.4" /></Icon>;
const MAP = <Icon><path d="M9 4L3 6.5v13.5L9 17.5l6 2.5l6-2.5V4l-6 2.5zM9 4v13.5M15 6.5v13.5" /></Icon>;
const GLASS = <Icon><path d="M11 4a7 7 0 1 0 0 14a7 7 0 0 0 0-14M20.5 20.5L16 16" /></Icon>;
const STAR = <Icon><path d="M12 3l2.8 5.9l6.4 .8l-4.7 4.4l1.2 6.3L12 17.3l-5.7 3.1l1.2-6.3L2.8 9.7l6.4-.8z" /></Icon>;
const LINES = <Icon><path d="M4 6h16M4 12h16M4 18h16" /></Icon>;

// On a phone (narrow screens) the menu groups give way to a bar along the bottom:
// Today, Map, Search, Mine and Menu, the last two opening a full-screen list.
export default function PhoneBar({ path, search, viewOnly }: Here & { viewOnly: boolean }) {
  const [sheet, setSheet] = useState<"mine" | "menu" | null>(null);
  useEffect(() => setSheet(null), [path]);
  const mine = GROUPS.find((g) => g.label === "Mine")?.links ?? [];
  const tap = (k: "mine" | "menu") => setSheet(sheet === k ? null : k);
  return (
    <>
      {sheet && (
        <div className="phone-sheet" role="dialog" aria-label={sheet === "mine" ? "Mine" : "All pages"} onClick={(e) => { if ((e.target as Element).closest("a")) setSheet(null); }}>
          <div className="phone-sheet-head"><b>{sheet === "mine" ? "Mine" : "All pages"}</b><button onClick={() => setSheet(null)}>Close</button></div>
          {sheet === "mine" ? <>
            <MineLists here={path + search} />
            <div className="nav-col-head">Kept</div>
            {mine.map((l) => <Link key={l.href} href={l.href} className={isOn(path, l.href, search) ? "active" : ""}>{l.label}</Link>)}
          </> : <PhoneMenu path={path} search={search} viewOnly={viewOnly} />}
        </div>
      )}
      <nav className="phone-bar" aria-label="Phone menu">
        <Link href="/briefing" className={!sheet && path === "/briefing" ? "active" : ""}>{SUN}Today</Link>
        <Link href="/" className={!sheet && path === "/" ? "active" : ""}>{MAP}Map</Link>
        <button onClick={() => window.dispatchEvent(new Event("worldmodel-search"))}>{GLASS}Search</button>
        <button className={sheet === "mine" ? "active" : ""} aria-expanded={sheet === "mine"} onClick={() => tap("mine")}>{STAR}Mine</button>
        <button className={sheet === "menu" ? "active" : ""} aria-expanded={sheet === "menu"} onClick={() => tap("menu")}>{LINES}Menu</button>
      </nav>
    </>
  );
}

// The five menus folded under one another, the one you are in open. The box at the top looks through all of
// them, and through the views of each page.
function PhoneMenu({ path, search, viewOnly }: Here & { viewOnly: boolean }) {
  const s = useSettings();
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<string[]>([groupsOn(path, search)[0] ?? "Today"]);
  const want = q.trim().toLowerCase();
  const groups = GROUPS.map((g) => {
    const favs = g.label === "Mine" ? (s.favourites ?? []).map((f) => ({ href: f.href, label: f.name, col: "Favourites", views: [] })) : [];
    const rows = [...favs, ...menuRows(g.links.filter((l) => isOffered(l.href, s, viewOnly)))];
    const links: (NavLink & { page?: string })[] = want
      ? rows.flatMap((r) => [r, ...r.views.map((v) => ({ ...v, col: r.col, page: pageName(v.href.split("?")[0]) }))]).filter((l) => l.label.toLowerCase().includes(want))
      : rows;
    return { label: g.label, links };
  }).filter((g) => g.links.length);
  return (
    <>
      <label className="phone-find">Find a page
        <input type="search" value={q} placeholder="Try land or price" onChange={(e) => setQ(e.target.value)} />
      </label>
      {!groups.length && <p className="ink-2">No page or view has that in its name.</p>}
      {groups.map((g) => {
        const isOpen = !!want || open.includes(g.label);
        return (
          <div key={g.label} className="phone-group">
            <button aria-expanded={isOpen} onClick={() => setOpen(isOpen ? open.filter((x) => x !== g.label) : [...open, g.label])}>
              <span>{g.label}</span><span className="count">{g.links.length} {want ? "found" : "links"}</span>
              <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round"><path d="M6 9l6 6 6-6" /></svg>
            </button>
            {isOpen && headings(g.links).map((c) => (
              <div key={c}>
                <div className="nav-col-head">{c}</div>
                <div className="phone-links">
                  {g.links.filter((l) => (l.col ?? "") === c).map((l) => <Link key={`${l.href} ${l.label}`} href={l.href} className={isOn(path, l.href, search) ? "active" : ""}>{l.label}{l.page && <span className="small muted">{l.page}</span>}</Link>)}
                </div>
              </div>
            ))}
          </div>
        );
      })}
    </>
  );
}
