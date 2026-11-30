// Country stress now: a 0-10 score per country from fighting, unrest, outages, travel advice,
// news volume and CrisisWatch (the API's /stress; parts in contract stress_now.yaml).

import { get } from "@/lib/api";

export type StressPart = { id: string; name: string; about: string; weight: number; scale: string; cap: number | null };
export type StressRow = { entity_id: string; name: string; score: number; week_change: number; rank: number; jumping: string[]; together: boolean;
  parts: Record<string, { value: number | string | null; score: number }> };
export type StressWorld = { day: string; fighting_to: string; crisiswatch_month: string | null; window_days: number; together: number;
  parts: StressPart[]; countries: StressRow[] };
export type StressOne = Omit<StressWorld, "countries"> & { of: number; row: StressRow | null };

export const stressApi = {
  world: () => get<StressWorld>("/stress"),
  one: (entity: string) => get<StressOne>(`/stress/${encodeURIComponent(entity)}`),
};

export function stressColour(score: number): string {
  return score >= 7 ? "#c92a2a" : score >= 4 ? "#f76707" : score >= 2 ? "#f2b705" : "#2f9e44";
}

// A part's value in words, as the table and card show it.
export function partValue(id: string, v: number | string | null): string {
  if (v === null || v === undefined || v === "") return "–";
  if (id === "crisiswatch") return String(v).replace("_", " ");
  if (id === "advisories") return ["no level", "normal", "caution", "reconsider", "do not travel"][Number(v)] ?? String(v);
  if (id === "news") return Number(v) > 0 ? `${(Number(v) + 1).toFixed(1)}× usual` : "usual";
  return Math.round(Number(v)).toLocaleString();
}

let cached: { at: number; p: Promise<StressWorld> } | null = null;
export function stressWorld(): Promise<StressWorld> {
  if (!cached || Date.now() - cached.at > 3600_000) {
    const mine = { at: Date.now(), p: stressApi.world() };
    mine.p.catch(() => { if (cached === mine) cached = null; });
    cached = mine;
  }
  return cached.p;
}
