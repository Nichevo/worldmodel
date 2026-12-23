"use client";

// The Settings page's frame: groups down the side, a Find box with filters, foldable sections and
// short setting rows. Every section stays in the page (hidden when its group is not open), so the Find
// box, the counts and old links like /settings#transport or /settings#keep-ships all work on the page itself.

import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { Settings } from "@/lib/api";
import { CardGuard } from "@/components/Grid";
import SettingsPresets from "@/components/SettingsPresets";
import { DEFAULT_SETTINGS, useSettings } from "@/lib/settings";

type Group = { id: string; name: string; blurb: string; sections: string[] };

// Groups in the order they are listed; each section id names a <Sec> on the page.
export const GROUPS: Group[] = [
  { id: "look", name: "Look and feel", blurb: "How maps, charts, popups and pickers look and behave.",
    sections: ["map-page", "look", "country-pages", "money", "events", "parties", "quality"] },
  { id: "maps", name: "Maps", blurb: "The base map, map pictures (relief, satellite, night lights), saved areas and map shapes.",
    sections: ["map-detail", "maps", "save-area", "shapes"] },
  { id: "briefing", name: "Briefing, Discover and news", blurb: "The page the app opens on, the map's events, Discover's checks and the news it reads.",
    sections: ["briefing", "discover", "news"] },
  { id: "transport", name: "Transport, ships and planes", blurb: "Ports, sea lanes, ships and planes now, routes, congestion, rail, rivers, networks and other live map layers.",
    sections: ["ports", "ships-now", "ship-schedules", "planes", "routes", "congestion", "networks", "energy-net", "live-other"] },
  { id: "topics", name: "Data by topic", blurb: "What each topic page fetches and how. Switching a source off keeps what is stored.",
    sections: ["markets", "forecasts", "places", "long-history", "relationships", "sectors", "internet", "climate", "weather", "nature", "land",
      "disease", "outlook", "predictions", "osint", "world", "packs", "city-pages"] },
  { id: "ai", name: "AI and satellite", blurb: "Ask AI with Ollama, web search, satellite spotting, satellite watches and projects being built.",
    sections: ["ai", "web-search", "spotting", "sat-watches", "projects", "shipyards"] },
  { id: "storage", name: "Storage and upkeep", blurb: "Limits, what is kept and for how long, the inbox, rebuilding, scheduled refresh and backups.",
    sections: ["storage-limits", "expiry", "looking-after", "limits", "history"] },
  { id: "tools", name: "Tools and access", blurb: "The public API, Find data, Query, the Data console, how the web app runs and the libraries it uses.",
    sections: ["api-access", "find-data", "query", "console", "web-app", "speed", "libraries", "reset"] },
];
const SEC_GROUP: Record<string, string> = Object.fromEntries(GROUPS.flatMap((g) => g.sections.map((s) => [s, g.id])));
const SEC_ORDER: Record<string, number> = Object.fromEntries(GROUPS.flatMap((g, gi) => g.sections.map((s, si) => [s, gi * 100 + si])));
// Ids that sections had before the page was split up, so old links still land.
const ALIASES: Record<string, string> = { transport: "ports" };
const groupName = (id: string) => GROUPS.find((g) => g.id === id)?.name ?? "";

const FILTERS: [string, string][] = [
  ["changed", "Changed from default"], ["off", "Switched off"], ["bg", "Runs in the background"], ["key", "Uses a key"],
];
const STORE = "worldmodel.settings.layout";
type Saved = { group?: string; open?: Record<string, boolean>; listHidden?: boolean };
const load = (): Saved => { try { return JSON.parse(localStorage.getItem(STORE) || "{}"); } catch { return {}; } };

type Ctx = { group: string; searching: boolean; open: Record<string, boolean>; toggle: (id: string) => void; counts: Record<string, [number, number]> };
const LayoutCtx = createContext<Ctx>({ group: "look", searching: false, open: {}, toggle: () => {}, counts: {} });

// One section: a header that folds it, with how many settings it holds and how many are changed.
export function Sec({ id, title, children }: { id: string; title: string; children: React.ReactNode }) {
  const c = useContext(LayoutCtx);
  const g = SEC_GROUP[id] ?? "tools";
  const open = c.searching || !!c.open[id];
  const [n, ch] = c.counts[id] ?? [0, 0];
  return (
    <section className="card set-sec" id={id} data-sec={id} data-group={g} data-title={title.toLowerCase()} data-name={title}
      style={{ order: SEC_ORDER[id] ?? 9999 }} hidden={!c.searching && g !== c.group}>
      <h2 className="set-sec-head">
        <button type="button" onClick={() => c.toggle(id)} aria-expanded={open}>
          <span className="set-arrow" aria-hidden="true">{open ? "▾" : "▸"}</span>
          <span className="set-title">
            {c.searching && <span className="set-crumb">{groupName(g)} › </span>}{title}
          </span>
          <span className="set-sum">
            {n > 0 ? `${n} setting${n === 1 ? "" : "s"}` : ""}{ch > 0 ? ` · ${ch} changed` : ""}
          </span>
        </button>
        <CopyLink id={id} label="Link to this section" />
      </h2>
      <div className="set-body" hidden={!open}><CardGuard>{children}</CardGuard></div>
    </section>
  );
}

function CopyLink({ id, label }: { id: string; label: string }) {
  const [done, setDone] = useState(false);
  const copy = () => {
    const url = `${location.origin}/settings#${id}`;
    history.replaceState(null, "", `#${id}`);
    navigator.clipboard?.writeText(url).then(() => { setDone(true); setTimeout(() => setDone(false), 1500); }).catch(() => {});
  };
  return (
    <button type="button" className="set-link" onClick={copy} title={label} aria-label={label}>
      {done ? "copied" : "#"}
    </button>
  );
}

// A hint split into one short line, the rest behind More detail, and the "Off:" / "Gives up:" part,
// which always shows so nothing is switched off without saying what it costs.
function splitHint(hint: string): { what: string; more: string; off: string } {
  const m = /(^|\s)(Off(?: \([^)]*\))?:|Gives up(?: \([^)]*\))?:|Breaks:)/.exec(hint);
  const head = m ? hint.slice(0, m.index).trim() : hint.trim();
  const off = m ? hint.slice(m.index).trim() : "";
  if (head.length <= 170) return { what: head, more: "", off };
  const s = /^(.{25,}?[.!?])\s+(?=[A-Z0-9(“"])/.exec(head);
  if (!s) return { what: head, more: "", off };
  return { what: s[1], more: head.slice(s[0].length).trim(), off };
}

const KEY_RE = /\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*_(?:API_KEY|KEY|TOKEN|EMAIL|PASSWORD|SECRET|CLIENT_ID)\b/g;
function tagsOf(text: string): { keys: string[]; bg: boolean } {
  return { keys: [...new Set(text.match(KEY_RE) ?? [])], bg: /while the app runs|in the background/i.test(text) };
}

const same = (a: unknown, b: unknown) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

// One setting: its name, a short line on what it does, what switching it off gives up, and its control.
export function SettingRow({ k, label, hint, off: isOff, children }: {
  k?: string; label: string; hint?: string; off?: boolean; children: React.ReactNode;
}) {
  const s = useSettings();
  const [more, setMore] = useState(false);
  const text = hint ?? "";
  const { what, more: rest, off } = splitHint(text);
  const t = tagsOf(text);
  const changed = !!k && k in DEFAULT_SETTINGS && !same(s[k as keyof Settings], DEFAULT_SETTINGS[k as keyof Settings]);
  return (
    <div className="field setting" id={k} data-k={k} data-s={`${label} ${text} ${k ?? ""}`.toLowerCase()}
      data-changed={changed ? "" : undefined} data-off={isOff ? "" : undefined} data-bg={t.bg ? "" : undefined}
      data-key={t.keys.length ? "" : undefined}>
      <div className="setting-text">
        <div className="setting-name">
          <span className="field-label">{label}</span>
          {changed && <span className="set-tag set-changed" title={`Default: ${JSON.stringify(DEFAULT_SETTINGS[k as keyof Settings])}`}>changed</span>}
          {t.keys.map((x) => <span key={x} className="set-tag">uses {x}</span>)}
          {t.bg && <span className="set-tag">runs in the background</span>}
          {k && <CopyLink id={k} label="Link to this setting" />}
        </div>
        {what && <div className="small ink-2">{what}</div>}
        {rest && (more
          ? <div className="small ink-2">{rest} <button type="button" className="link small" onClick={() => setMore(false)}>Less</button></div>
          : <button type="button" className="link small" onClick={() => setMore(true)}>More detail</button>)}
        {off && <div className="small set-off">{off}</div>}
      </div>
      <div className="field-control">{children}</div>
    </div>
  );
}

// Marks rows that match the Find box and filters, and hides everything else in a section,
// except where the section's own name matches (then the whole section shows).
function applyFind(root: HTMLElement, q: string, filter: string): number {
  root.querySelectorAll("[data-sx-hide]").forEach((el) => el.removeAttribute("data-sx-hide"));
  root.querySelectorAll(".sx-hit").forEach((el) => el.classList.remove("sx-hit"));
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length && !filter) return 0;
  let total = 0;
  root.querySelectorAll<HTMLElement>(".set-sec").forEach((sec) => {
    const body = sec.querySelector<HTMLElement>(".set-body");
    if (!body) return;
    const titleHit = !filter && words.length > 0 && words.every((w) => (sec.dataset.title ?? "").includes(w));
    let hits = 0;
    body.querySelectorAll<HTMLElement>(".setting").forEach((row) => {
      const text = row.dataset.s ?? (row.textContent ?? "").toLowerCase();
      const ok = (titleHit || words.every((w) => text.includes(w)))
        && (filter !== "changed" || row.hasAttribute("data-changed"))
        && (filter !== "off" || row.hasAttribute("data-off"))
        && (filter !== "bg" || row.hasAttribute("data-bg"))
        && (filter !== "key" || row.hasAttribute("data-key"));
      if (ok) { row.classList.add("sx-hit"); hits++; }
    });
    total += hits;
    if (titleHit) return;
    if (!hits) { sec.setAttribute("data-sx-hide", ""); return; }
    const prune = (el: Element) => {
      for (const c of Array.from(el.children)) {
        if (c.classList.contains("sx-hit")) continue;
        if (c.querySelector(".sx-hit")) prune(c);
        else c.setAttribute("data-sx-hide", "");
      }
    };
    prune(body);
  });
  return total;
}

export default function SettingsLayout({ msg, onResetGroup, children }: {
  msg: string | null; onResetGroup: (patch: Partial<Settings>) => void; children: React.ReactNode;
}) {
  const s = useSettings();
  const [group, setGroup] = useState("look");
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [listHidden, setListHidden] = useState(false);
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState("");
  const [counts, setCounts] = useState<Record<string, [number, number]>>({});
  const [titles, setTitles] = useState<Record<string, string>>({});
  const [found, setFound] = useState(0);
  const ready = useRef(false);
  const root = useRef<HTMLDivElement>(null);
  const searching = !!q.trim() || !!filter;

  // Go to an element by id: open its group and section, then scroll to it.
  const goTo = useCallback((raw: string) => {
    if (!raw) return;
    const id = ALIASES[raw] ?? raw;
    if (id === "keys") { location.replace("/data#keys"); return; }
    const g = GROUPS.find((x) => `g-${x.id}` === id);
    if (g) { setGroup(g.id); return; }
    const el = document.getElementById(id);
    const sec = el?.closest<HTMLElement>("[data-sec]");
    if (!el || !sec) return;
    setQ(""); setFilter("");
    setGroup(sec.dataset.group ?? "look");
    setOpen((o) => ({ ...o, [sec.dataset.sec!]: true }));
    window.setTimeout(() => el.scrollIntoView({ block: el === sec ? "start" : "center" }), 60);
  }, []);

  // First visit: what was open last time, then the link's #id or ?q= wins.
  useLayoutEffect(() => {
    const saved = load();
    if (saved.group && GROUPS.some((g) => g.id === saved.group)) setGroup(saved.group);
    if (saved.open) setOpen(saved.open);
    if (saved.listHidden) setListHidden(true);
    const sp = new URLSearchParams(location.search);
    if (sp.get("q")) setQ(sp.get("q")!);
    ready.current = true;
  }, []);
  useEffect(() => {
    // The page draws after its settings load, so look for the target a little later too.
    const h = () => goTo(decodeURIComponent(location.hash.slice(1)));
    const t = window.setTimeout(h, 250);
    window.addEventListener("hashchange", h);
    return () => { window.clearTimeout(t); window.removeEventListener("hashchange", h); };
  }, [goTo]);
  useEffect(() => {
    if (ready.current) localStorage.setItem(STORE, JSON.stringify({ group, open, listHidden }));
  }, [group, open, listHidden]);

  // Counts per section (settings, changed), after every change of settings.
  useEffect(() => {
    if (!root.current) return;
    const c: Record<string, [number, number]> = {};
    const t: Record<string, string> = {};
    root.current.querySelectorAll<HTMLElement>(".set-sec").forEach((sec) => {
      t[sec.dataset.sec!] = sec.dataset.name ?? sec.dataset.sec!;
      c[sec.dataset.sec!] = [sec.querySelectorAll(".setting").length, sec.querySelectorAll(".setting[data-changed]").length];
    });
    setCounts((old) => (same(old, c) ? old : c));
    setTitles((old) => (same(old, t) ? old : t));
  }, [s, children]);
  useEffect(() => {
    if (root.current) setFound(applyFind(root.current, q, searching ? filter : ""));
  }, [q, filter, searching, s, counts]);

  const ctx = useMemo<Ctx>(() => ({
    group, searching, open, counts, toggle: (id) => setOpen((o) => ({ ...o, [id]: !o[id] })),
  }), [group, searching, open, counts]);
  const cur = GROUPS.find((g) => g.id === group) ?? GROUPS[0];
  const groupCount = (g: Group) => g.sections.reduce((n, id) => n + (counts[id]?.[0] ?? 0), 0);
  const groupChanged = (g: Group) => g.sections.reduce((n, id) => n + (counts[id]?.[1] ?? 0), 0);
  const total = GROUPS.reduce((n, g) => n + groupCount(g), 0);
  const setAll = (v: boolean) => setOpen((o) => ({ ...o, ...Object.fromEntries(cur.sections.map((id) => [id, v])) }));
  const pick = (id: string) => { setGroup(id); setQ(""); setFilter(""); window.scrollTo({ top: 0 }); };
  const resetGroup = () => {
    const keys = new Set<string>();
    root.current?.querySelectorAll<HTMLElement>(`.set-sec[data-group="${group}"] .setting[data-k]`).forEach((r) => keys.add(r.dataset.k!));
    const patch = Object.fromEntries([...keys].filter((k) => k in DEFAULT_SETTINGS).map((k) => [k, DEFAULT_SETTINGS[k as keyof Settings]]));
    if (Object.keys(patch).length && window.confirm(`Put the ${Object.keys(patch).length} settings in ${cur.name} back to their defaults?`))
      onResetGroup(patch as Partial<Settings>);
  };

  return (
    <div className="settings">
      <div className="set-top">
        <div className="set-title-block">
          <h1>Settings</h1>
          <p className="ink-2 small" style={{ margin: 0 }}>
            {total > 0 ? `${total} settings in ${GROUPS.length} groups. ` : ""}Changes save at once and are kept in your user folder beside
            the data, so updates never reset them.{msg && <span className="muted"> {msg}</span>}
          </p>
        </div>
        <div className="set-find">
          <label htmlFor="set-find" className="small ink-2">Find a setting (its name, what it does, or its key)</label>
          <input id="set-find" type="search" value={q} onChange={(e) => setQ(e.target.value)}
            placeholder="e.g. ships, keep, Ollama, key, MB" autoComplete="off" />
          <div className="set-filters" role="group" aria-label="Show only">
            {FILTERS.map(([id, label]) => (
              <button key={id} type="button" className={filter === id ? "on" : ""} aria-pressed={filter === id}
                onClick={() => setFilter(filter === id ? "" : id)}>{label}</button>
            ))}
          </div>
        </div>
      </div>

      {!searching && <SettingsPresets />}

      <div className="set-wrap">
        {!listHidden && (
          <nav className="set-nav" aria-label="Settings groups">
            <div className="set-nav-head small ink-2">
              <span>Groups</span>
              <button type="button" className="link small" onClick={() => setListHidden(true)}>Hide list</button>
            </div>
            {GROUPS.map((g) => {
              const sel = g.id === group && !searching;
              const ch = groupChanged(g);
              return (
                <div key={g.id}>
                  <button type="button" className={`set-group${sel ? " on" : ""}`} aria-current={sel ? "true" : undefined} onClick={() => pick(g.id)}>
                    <span className="set-group-name">{g.name}</span>
                    {ch > 0 && <span className="set-dot" title={`${ch} changed from default`} />}
                    <span className="muted small">{groupCount(g) || ""}</span>
                  </button>
                  {sel && (
                    <div className="set-nav-secs">
                      {g.sections.map((id) => (
                        <a key={id} href={`#${id}`} onClick={(e) => { e.preventDefault(); history.replaceState(null, "", `#${id}`); goTo(id); }}>
                          {titles[id] ?? id}
                        </a>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
            <p className="small ink-2 set-nav-foot">Keys for sources are on <a href="/data#keys">Data status, Keys</a>.</p>
          </nav>
        )}

        <main className="set-main">
          {listHidden && (
            <div><button type="button" className="set-show-list small" onClick={() => setListHidden(false)}>Show groups list</button></div>
          )}
          {searching ? (
            <div className="set-main-head">
              <h2 style={{ margin: 0 }}>
                {found} setting{found === 1 ? "" : "s"}{q.trim() ? ` match “${q.trim()}”` : ""}
                {filter ? ` · ${FILTERS.find(([id]) => id === filter)![1]}` : ""}
              </h2>
              <button type="button" className="link" onClick={() => { setQ(""); setFilter(""); }}>Clear and go back to {cur.name}</button>
            </div>
          ) : (
            <div className="set-main-head">
              <div>
                <h2 style={{ margin: 0 }}>{cur.name}</h2>
                <p className="small ink-2" style={{ margin: "2px 0 0" }}>{cur.blurb}</p>
              </div>
              <div className="set-main-tools small">
                <button type="button" className="link" onClick={() => setAll(true)}>Open all</button>
                <button type="button" className="link" onClick={() => setAll(false)}>Fold all</button>
                <button type="button" className="link" onClick={resetGroup}>Reset this group</button>
              </div>
            </div>
          )}
          {searching && found === 0 && <div className="card small ink-2">Nothing matches. Try a shorter word, or clear the filter.</div>}
          <div className="set-secs" ref={root}>
            <LayoutCtx.Provider value={ctx}>{children}</LayoutCtx.Provider>
          </div>
        </main>
      </div>
    </div>
  );
}
