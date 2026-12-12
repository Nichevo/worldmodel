// Country stress now: a 0-10 score per country from up to 20 parts in five groups (the API's /stress; parts,
// weights, sources and scales in contract stress_now.yaml). Each row carries every part's figure, 0-10 score and
// the points it adds (they add up to the score), so the page can show where a score comes from.

import { get } from "@/lib/api";

export type StressPart = { id: string; name: string; about: string; weight: number; scale: string; cap: number | null; group: string;
  source: string; upto: string; how: string; research: string | null; history: boolean; missing: "zero" | "skip" };
export type StressGroup = { id: string; name: string };
export type StressCell = { value: number | string | null; shown: string; score: number | null; points: number | null };
export type StressRow = { entity_id: string; name: string; score: number; week_change: number; rank: number; jumping: string[]; together: boolean;
  parts: Record<string, StressCell>; groups: Record<string, number>; main: string | null; known: number; of: number; weeks: number[];
  high: number; deaths3: number | null; building_up: boolean; ahead?: Record<string, number> };
export type StressWorld = { day: string; fighting_to: string; crisiswatch_month: string | null; window_days: number; together: number;
  pressures_month: string | null; parts: StressPart[]; groups: StressGroup[]; total_weight: number; week_ends: string[];
  building_up: { high_pressures: number; max_deaths3: number } | null; original: boolean; pressures: boolean; countries: StressRow[] };
export type StressOne = Omit<StressWorld, "countries"> & { of: number; row: StressRow | null };
export type StressPastRow = { entity_id: string; name: string; months_high: number; last_high: string | null;
  worst: { month: string; score: number; groups: string[] }; strip: number[]; mean: number };
export type StressPast = { months: string[]; parts: string[]; at_least: number; countries: StressPastRow[] };
export type StressPastOne = { entity_id: string; name: string; months: string[]; part_ids: string[]; scores: number[];
  by_part: Record<string, (number | null)[]> };

export const stressApi = {
  world: (ahead = false) => get<StressWorld>("/stress", ahead ? { ahead: "true" } : {}),
  one: (entity: string) => get<StressOne>(`/stress/${encodeURIComponent(entity)}`),
  past: (atLeast = 5) => get<StressPast>("/stress/past", { at_least: atLeast }),
  pastOne: (entity: string) => get<StressPastOne>(`/stress/past/${encodeURIComponent(entity)}`),
};

export function stressColour(score: number): string {
  return score >= 7 ? "#c92a2a" : score >= 4 ? "#f76707" : score >= 2 ? "#f2b705" : "#2f9e44";
}

// Strong, fixed colours for the five groups (the split bars, the key and the map).
export const GROUP_COLOUR: Record<string, string> = {
  violence: "#c8371e", unrest: "#7b4fbf", money: "#c9971a", nature: "#2b8a9e", people: "#6b7a8f",
};

// A part's figure in words, where the API sent none (older answers).
export function partValue(id: string, v: number | string | null, shown?: string): string {
  if (shown) return shown;
  if (v === null || v === undefined || v === "") return "–";
  if (id === "crisiswatch") return String(v).replace("_", " ");
  if (id === "advisories") return ["no level", "normal", "caution", "reconsider", "do not travel"][Number(v)] ?? String(v);
  if (id === "news" || id === "attention") return Number(v) > 0 ? `${(Number(v) + 1).toFixed(1)}× usual` : "usual";
  return Math.round(Number(v)).toLocaleString();
}

let cached: { at: number; ahead: boolean; p: Promise<StressWorld> } | null = null;
export function stressWorld(ahead = false): Promise<StressWorld> {
  if (!cached || Date.now() - cached.at > 3600_000 || (ahead && !cached.ahead)) {
    const mine = { at: Date.now(), ahead, p: stressApi.world(ahead) };
    mine.p.catch(() => { if (cached === mine) cached = null; });
    cached = mine;
  }
  return cached.p;
}

// The map layer's choice: the score, one group's points (scaled to 0-10 of that group's share) or one part's 0-10.
export function stressMapValue(r: StressRow, by: string, w: StressWorld): { value: number; label: string } | null {
  if (!by || by === "score") return { value: r.score, label: "Stress now" };
  const g = w.groups.find((x) => x.id === by);
  if (g) {
    const wt = w.parts.filter((p) => p.group === by).reduce((a, p) => a + p.weight, 0);
    const pts = r.groups[by] ?? 0;
    return { value: wt ? Math.min(10, (pts * w.total_weight) / wt) : 0, label: g.name };
  }
  const p = w.parts.find((x) => x.id === by);
  const c = r.parts[by];
  if (!p || !c || c.score === null) return null;
  return { value: c.score, label: p.name };
}
