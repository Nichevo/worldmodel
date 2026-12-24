// The search behind both boxes (the menu bar's and Ctrl+K): pages and their views, figures, places and map layers,
// in groups, the best match first. The first line is what Enter opens.
import { useEffect, useMemo, useState } from "react";
import { api, type SearchHit } from "@/lib/api";
import { isOffered, JUMP_ITEMS } from "@/lib/menu";
import { looksLikeQuery } from "@/lib/query";
import { useSettings, useViewOnly } from "@/lib/settings";
import { MAP_LAYERS, mapIndicatorHref, mapLayersHref } from "@/lib/workspace";

export type FoundGroup = "Pages and views" | "Figures" | "Places" | "Map layers" | "Recent" | "";
// also: a second way to open it (a figure's page, or the figure on the map)
export type Found = { key: string; group: FoundGroup; label: string; detail: string; href: string; entity?: string; also?: { label: string; href: string } };
type Scored = Found & { score: number };

const LIMIT: Record<FoundGroup, number> = { "": 1, "Recent": 0, "Places": 6, "Pages and views": 6, "Figures": 6, "Map layers": 4 };
// On the same score: a country before a page ("pol" is Poland, then Pollution), a page before a figure.
const ORDER: FoundGroup[] = ["", "Places", "Pages and views", "Figures", "Map layers"];
// What a place loses to a page, a figure or a country that matches as well: a city a little, a county or region a lot.
const BEHIND: Record<string, number> = { city: 1, subnational: 3 };

// 5 the whole name, 4 its start, 3 the start of a word (each word typed starts one), 1 inside a word.
export function matchScore(text: string, want: string): number {
  const t = text.toLowerCase();
  if (t === want) return 5;
  if (t.startsWith(want)) return 4;
  const words = t.split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  if (want.split(/\s+/).every((w) => words.some((x) => x.startsWith(w)))) return 3;
  return want.length >= 3 && t.includes(want) ? 1 : 0;
}

function fromApi(h: SearchHit, want: string): Scored {
  if (h.kind === "indicator") {
    return { key: `i:${h.id}`, group: "Figures", label: h.name, detail: h.unit || h.detail, href: `/indicator/${h.id}`, also: { label: "on the map", href: mapIndicatorHref(h.id) },
      score: Math.max(matchScore(h.name, want), h.score <= 3 ? 0.9 : 0.4) }; // else found by another name for it, or in its description
  }
  const kind = h.detail.replaceAll("_", " ");
  return { key: `${h.kind}:${h.id}`, group: "Places", label: h.name, detail: h.kind === "city" ? `city, ${h.within ?? ""}` : h.detail === "subnational" ? h.within ?? "" : kind,
    href: `/${h.kind}/${h.id}`, entity: h.kind === "entity" ? h.id : undefined,
    score: (h.score === 0 ? 5 : Math.max(matchScore(h.name, want), 0.9)) - (BEHIND[h.detail] ?? 0) };
}

const PAGES = JUMP_ITEMS.map((j) => ({ key: `p:${j.href}:${j.label}`, group: "Pages and views" as const, label: j.label, detail: j.view ? j.detail : "page", about: j.view ? j.about ?? "" : j.detail, on: j.view ? j.detail : "", href: j.href }));
const LAYERS = MAP_LAYERS.map((m) => ({ key: `l:${m.id}`, group: "Map layers" as const, label: m.label, detail: "on the map", about: m.hint ?? "", on: "", href: mapLayersHref(m.letter) }));

export function rank(want: string, hits: SearchHit[], offered: (href: string) => boolean = () => true): Found[] {
  const w = want.trim().toLowerCase();
  if (!w) return [];
  // a view with its page's name counts for less than a name alone ("sectors prices"), and the note about it for less again
  const own = [...PAGES.filter((p) => offered(p.href)), ...LAYERS].map((i) => {
    const s = matchScore(i.label, w);
    const more = i.on && matchScore(`${i.label} ${i.on}`, w) >= 3 ? 1.5 : matchScore(`${i.label} ${i.on} ${i.about}`, w) >= 3 ? 0.5 : 0;
    return { ...i, score: s >= 3 ? s : Math.max(s, more) };
  }).filter((i) => i.score > 0);
  const all: Scored[] = [...own, ...hits.map((h) => fromApi(h, w))];
  const groups = ORDER.map((g) => {
    // the API's own order holds between equals (bigger cities first); pages by the shorter name
    const items = all.filter((i) => i.group === g).sort((a, b) => b.score - a.score || (g === "Pages and views" ? a.label.length - b.label.length : 0)).slice(0, LIMIT[g]);
    return { g, items, best: items[0]?.score ?? 0 };
  }).filter((x) => x.items.length);
  groups.sort((a, b) => b.best - a.best || ORDER.indexOf(a.g) - ORDER.indexOf(b.g));
  return groups.flatMap((x) => x.items.map(({ key, group, label, detail, href, entity, also }) => ({ key, group, label, detail, href, entity, also })));
}

// The list for what is typed so far. `waiting` is true until the figures and places for these words are in,
// so Enter pressed quickly can wait for them rather than open the wrong thing.
export function useFind(q: string, on = true): { items: Found[]; waiting: boolean } {
  const want = q.trim();
  const settings = useSettings(), viewOnly = useViewOnly();
  const [got, setGot] = useState<{ q: string; hits: SearchHit[] }>({ q: "", hits: [] });
  const ask = on && want.length >= 2;
  useEffect(() => {
    if (!ask || got.q === want) return;
    let live = true;
    const done = (hits: SearchHit[]) => { if (live) setGot({ q: want, hits }); };
    const t = setTimeout(() => api.search(want, true).then(done).catch(() => done([])), 120);
    return () => { live = false; clearTimeout(t); };
  }, [want, ask, got.q]);
  const items = useMemo(() => {
    if (!want) return [];
    const found = rank(want, want.length >= 2 ? got.hits : [], (href) => isOffered(href, settings, viewOnly));
    // a question in words ("countries with GDP over 1 trillion") is for the Query page
    return looksLikeQuery(want) ? [{ key: "q", group: "" as const, label: `Run as a query: ${want}`, detail: "Query page", href: `/query?t=${encodeURIComponent(want)}` }, ...found] : found;
  }, [want, got, settings, viewOnly]);
  return { items, waiting: ask && got.q !== want };
}
