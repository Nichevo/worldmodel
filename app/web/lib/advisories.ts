// Travel advisories: four governments' advice on one 1-4 scale, the colours the map and the
// country card share, and one cached reading for the map layer.

import { api, type AdvisoryRow, type AdvisoryWorld } from "@/lib/api";

export type RegisterId = "nz" | "au" | "gb" | "us";
export const REGISTER_IDS: RegisterId[] = ["nz", "au", "gb", "us"];
export const REGISTER_SHORT: Record<string, string> = { nz: "NZ", au: "Australia", gb: "UK", us: "US", strictest: "the strictest of the four" };

// 1 normal, 2 increased caution, 3 reconsider travel, 4 do not travel (0: no level given).
export const ADV_LEVEL: Record<number, string> = { 0: "No level given", 1: "Normal precautions", 2: "Increased caution", 3: "Reconsider travel", 4: "Do not travel" };
export const ADV_COLOUR: Record<number, string> = { 0: "#adb5bd", 1: "#2f9e44", 2: "#f2b705", 3: "#f76707", 4: "#c92a2a" };

export function levelOf(row: AdvisoryWorld["countries"][string] | undefined, by: string): { level: number; parts: boolean; words: string | null } | null {
  if (!row) return null;
  if (by === "strictest") {
    const s = row.strictest;
    if (!s?.level) return null;
    const r = s.by.map((k) => row[k as RegisterId]).find(Boolean) as AdvisoryRow | undefined;
    return { level: s.level, parts: !!r?.parts, words: `${s.by.map((k) => REGISTER_SHORT[k] ?? k).join(", ")}: ${r?.words ?? ADV_LEVEL[s.level]}` };
  }
  const r = row[by as RegisterId];
  return r ? { level: r.level, parts: !!r.parts, words: r.words } : null;
}

let cached: { at: number; p: Promise<AdvisoryWorld> } | null = null;

// One reading per hour for the map (the server reads the registers at most daily anyway).
export function advisoryWorld(): Promise<AdvisoryWorld> {
  if (!cached || Date.now() - cached.at > 3600_000) {
    const p = api.advisories();
    const mine = { at: Date.now(), p };
    p.then((w) => { if (w.updating && cached === mine) mine.at = Date.now() - 3540_000; }) // ask again in a minute
      .catch(() => { if (cached === mine) cached = null; });
    cached = mine;
  }
  return cached.p;
}
