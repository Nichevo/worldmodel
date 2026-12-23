// The main map's Newsdesk stories layer: Newsdesk's stories of the last three days, each on a town its events name,
// else a big city named in it, else its country (one numbered badge per country). Bigger for a higher Newsdesk score, coloured by
// its first theme, fainter the longer since it was last reported. Click one for the story panel (NewsdeskPanel).

import { api, type NewsdeskMap, type NewsdeskMapStory } from "@/lib/api";
import { cssVar } from "@/lib/colors";

export const NEWSDESK_LETTER = "œ";

// Newsdesk's themes (its themes.py), in the order a story's colour is picked, with their colours.
export const ND_THEMES: { id: string; label: string; color: string }[] = [
  { id: "conflict", label: "Conflict and security", color: "--div-neg-3" },
  { id: "politics", label: "Politics and government", color: "--series-7" },
  { id: "economy", label: "Economy and trade", color: "--series-6" },
  { id: "markets", label: "Markets and finance", color: "--series-5" },
  { id: "climate", label: "Climate and environment", color: "--series-3" },
  { id: "population", label: "Population and health", color: "--series-2" },
  { id: "food", label: "Food and farming", color: "--series-8" },
  { id: "infrastructure", label: "Infrastructure and big projects", color: "--series-1" },
  { id: "technology", label: "Technology", color: "--series-4" },
  { id: "cyber", label: "Cyber attacks", color: "#495057" },
  { id: "society", label: "Society, law and rights", color: "#c2255c" },
  { id: "other", label: "No theme", color: "--muted" },
];
const BY_ID = new Map(ND_THEMES.map((t) => [t.id, t]));

export const themeLabel = (id: string) => BY_ID.get(id)?.label ?? id;
export function themeColor(id: string): string {
  const c = BY_ID.get(id)?.color ?? "--muted";
  return c.startsWith("--") ? cssVar(c) || "#888" : c;
}

// The theme a story is drawn in: its first theme that is shown, in the order above ("other" when it has none).
export function storyTheme(st: NewsdeskMapStory, hidden: string[] = []): string | null {
  const own = (st.themes ?? []).filter((t) => BY_ID.has(t));
  const all = own.length ? ND_THEMES.map((t) => t.id).filter((t) => own.includes(t)) : ["other"];
  return all.find((t) => !hidden.includes(t)) ?? null;
}

// Hours since a time (null when there is none).
export const hoursAgo = (t: string | null | undefined, now = Date.now()) => {
  const ms = t ? Date.parse(t) : NaN;
  return Number.isFinite(ms) ? Math.max(0, (now - ms) / 3_600_000) : null;
};

let read: { at: number; p: Promise<NewsdeskMap> } | null = null;
// Kept for 5 minutes: Newsdesk writes its summary every few minutes and the server keeps it until it changes.
export function newsdeskMap(force = false): Promise<NewsdeskMap> {
  if (force || !read || Date.now() - read.at > 300_000) {
    const p = api.newsdeskMap();
    p.catch(() => { if (read?.p === p) read = null; });
    read = { at: Date.now(), p };
  }
  return read.p;
}

// How far back the map's news layers reach (Newsdesk stories, News watch, war updates), one choice for all three
// (setting map_news_window). The other timed layers keep the map's own window.
export const NEWS_WINDOWS = [
  { id: "6h", label: "6 hours", hours: 6 }, { id: "24h", label: "24 hours", hours: 24 },
  { id: "3d", label: "3 days", hours: 72 }, { id: "7d", label: "7 days", hours: 168 },
] as const;
export type NewsWindow = (typeof NEWS_WINDOWS)[number];
export const newsWindow = (id?: string | null): NewsWindow => NEWS_WINDOWS.find((w) => w.id === id) ?? NEWS_WINDOWS[1];

// The map's news groups draw each story in a slot: Newsdesk's themes in the order above, then News watch.
export const WATCH_SLOT = ND_THEMES.length;
export const slotOf = (theme: string) => Math.max(0, ND_THEMES.findIndex((t) => t.id === theme));
