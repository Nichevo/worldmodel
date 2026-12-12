// What comes before fighting: sixteen pressures scored month by month against each country's own usual
// (0 = usual, 2 = well above, capped at 4), lined up against deaths in fighting; and the research notes
// (contract catalogues/research.yaml) shown beside forecast inputs, pressures and conditions.

import { get } from "@/lib/api";

export type Pressure = { id: string; group: string; label: string; kind: string; measure: string; freq: string; data: string;
  countries: number; unit: string; research: string };
export type Condition = { id: string; label: string; indicator: string | null; unit: string; split: number; risky: "high" | "low";
  yes: string; no: string };
export type PressuresMeta = { pressures: Pressure[]; groups: Record<string, string>; conditions: Condition[]; high: number; cap: number;
  latest: string; first: string; measures: Record<string, string> };
export type PressureMapRow = { entity_id: string; name: string; value: number; high: string[]; deaths3: number; shown: string };
export type PressureMap = { month: string; pressure: string; rows: PressureMapRow[] };
export type Pooled = { ratio: number; lo: number; hi: number; countries: number };
export type CheckRow = Pooled & { id: string; label: string; months: number; before: Pooled | null; clear: boolean; research: string };
export type PressureCheck = { measure: string; measure_label?: string; where: string; side?: string; where_label?: string; after?: number[];
  rows: CheckRow[]; high?: number; note?: string };
export type WatchRow = { entity_id: string; name: string; count: number; pressures: { id: string; label: string; score: number; shown: string }[];
  conditions: Record<string, number | null>; deaths3: number; quiet: boolean; fighting?: number; fighting_start?: number };
export type PressureWatch = { month: string; rows: WatchRow[] };
export type PressureCountry = { entity_id: string; name: string; months: string[];
  strips: { id: string; label: string; group: string; scores: (number | null)[] }[]; deaths: (number | null)[];
  conditions: (Condition & { value: number | null; holds: boolean | null })[];
  own: { ratio: number; n: number; text: string } | null; now: { id: string; label: string; score: number; shown: string }[] };

export type StudyLine = { id: string; who: string; year: number; title: string; where?: string; kind?: string; url: string; doi?: string;
  free?: boolean; finding?: string; numbers?: string; covers?: string; caveat?: string; says: "supports" | "mixed" | "against"; note?: string };
export type Ours = { text: string; value?: number | null; lo?: number | null; hi?: number | null; n?: number | null; unit?: string; href?: string };
export type ResearchNoteData = { key: string; main: string; claim: string; facts: string[]; studies: StudyLine[]; ours: Ours | null; ours_key?: string | null };

export const pressuresApi = {
  meta: () => get<PressuresMeta>("/pressures/meta"),
  map: (pressure: string, month?: string) => get<PressureMap>("/pressures/map", { pressure, month }),
  check: (measure = "deaths", where = "all", side = "yes") => get<PressureCheck>("/pressures/check", { measure, where, side }),
  watch: () => get<PressureWatch>("/pressures/watch"),
  country: (id: string, months = 240) => get<PressureCountry>(`/pressures/country/${encodeURIComponent(id)}`, { months }),
  research: (at: string[], ours = true) =>
    get<{ notes: Record<string, ResearchNoteData>; off: boolean }>("/research", { at: at.join(","), ours: ours ? undefined : "false" }),
};

/** Colour for a pressure score: grey at usual or below, rising through amber to red at the cap. */
export function scoreColor(v: number | null | undefined, high = 1.5): string {
  if (v == null) return "transparent";
  if (v < 0.5) return "var(--surface-2, #eee)";
  if (v < high) return "#f2c879";
  if (v < 2.5) return "#e8853d";
  return "#c8371e";
}

export const times = (r: number | null | undefined) => (r == null ? "–" : `${r.toFixed(r >= 10 ? 0 : 2)}×`);
