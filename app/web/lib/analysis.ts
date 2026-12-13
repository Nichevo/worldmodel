import { get } from "@/lib/api";

// Part 7 analysis tools: two periods, leaders and outcomes, if a supplier stopped,
// where a number came from, and the world as 100 people (app/api/worldmodel_api/analysis.py).

export type PeriodRow = { indicator_id: string; name: string; unit: string; decimals: number | null;
  a: number | null; b: number | null; change: number | null; better: "higher" | "lower" | "neither"; good: boolean | null;
  a_years: number[]; b_years: number[]; rank_a: number | null; rank_b: number | null; of_a: number; of_b: number };
export type Periods = { entity: string; name: string; a: [number, number]; b: [number, number]; peers: string | null;
  peers_name: string | null; event: string | null; rows: PeriodRow[] };

export type LeaderCell = { indicator_id: string; how: "mean" | "change"; value: number | null; peers: number | null;
  better: string; vs_peers: boolean | null };
export type LeaderTerm = { leader: string; party: string | null; color: string | null; from: string; to: string | null;
  first: number; last: number; cells: LeaderCell[]; better_of: number; of: number };
export type Leaders = { entity: string; office: string; peers: string[]; peer_names: Record<string, string>;
  figures: { indicator_id: string; how: "mean" | "change"; name: string; unit: string; decimals: number | null }[];
  terms: LeaderTerm[] };

export type SupplierRow = { entity_id: string; value: number; share: number | null };
export type Supplier = { supplier: string; supplier_name: string; stage: string; stage_name: string; sector: string;
  sector_name: string; years: number[]; unit: string; year: number | null; total?: number; world?: number;
  share_of_world?: number | null; rest_vs_them?: number | null; buyers: SupplierRow[]; most_reliant?: SupplierRow[];
  others: SupplierRow[]; note?: string };
export type Stage = { id: string; name: string; sector: string; sector_name: string };

export type SourceRow = { source_id: string; source_name: string; publisher?: string | null; url?: string | null;
  licence?: string | null; series?: string | null; rank?: number | null; notes?: string | null; value?: number | null;
  status?: string | null; vintage?: string | null; release?: string | null; fetched?: string | null; origin?: string | null;
  period?: string | null; steps: string[] };
export type Provenance = { entity: string; name: string; indicator_id: string; indicator_name: string; unit: string;
  decimals: number | null; year: number; shown: SourceRow | null; others: SourceRow[];
  estimate: { method: string; from_year: number | null; to_year: number | null; other_source: string | null } | null;
  built_at: string | null };

export type Hundred = { entity: string; name: string; people: number | null; each: number | null;
  rows: { key: string; title: string; indicator_id?: string; year: number | null; groups: { label: string; people: number }[] }[] };

export const analysis = {
  periods: (p: { entity?: string; a?: string; b?: string; event?: string; peers?: string; indicators?: string }) =>
    get<Periods>("/analysis/periods", p),
  leaders: (entity: string, peers?: string) => get<Leaders>(`/analysis/leaders/${encodeURIComponent(entity)}`, { peers }),
  supplier: (supplier: string, stage: string, year?: number) => get<Supplier>("/analysis/supplier", { supplier, stage, year }),
  stages: () => get<{ stages: Stage[] }>("/analysis/stages"),
  source: (entity: string, indicator: string, year: number, freq = "A") =>
    get<Provenance>("/analysis/source", { entity, indicator, year, freq }),
  hundred: (entity = "world") => get<Hundred>("/analysis/hundred", { entity }),
};
