// Land use in view (the map page's panel): what the API works out and the ways it can be shown.
import { get } from "@/lib/api";

export type Working = { state: "working"; done: number; of: number; step?: string } | { state: "failed"; error: string }
  | { state: "too_big"; error: string } | { state: "none"; note: string };

export type Biggest = { name: string | null; km2: number; lon: number; lat: number };
export type KindRow = {
  id: string; label: string; colour: string; km2: number; once_km2: number; count: number;
  made_of: Record<string, number>; biggest: Biggest[];
};
export type Satellite = {
  year: number; whole: Record<string, number>; inside: Record<string, Record<string, number>>;
  labels: Record<string, [string, string]>; attribution: string;
} | null;
export type ViewResult = {
  state: "done"; box: number[]; zoom: number; pieces: number; missing: number; area_km2: number; water_km2: number;
  land_km2: number; mapped_km2: number; kinds: KindRow[]; satellite?: Satellite | null; more?: boolean; ready?: { built: string; square_m: number }; step?: string; worked_out: string; attribution: string;
};
export type Shares = { land_km2: number; mapped_km2: number; share: Record<string, number>; share_full: Record<string, number> };
export type CompareResult = ({ state: "done"; country: Shares; region_totals: (Shares & { name: string }) | null; worked_out: string }
  | Working) & { country_name?: string; region?: { id: string; name: string } | null };
export type TotalsResult = ({ state: "done"; entity: string; iso3: string } & Shares) | Working;
export type TimeRow = { id: string; label: string; colour: string; values: number[] };
export type TimeResult = ({ state: "done"; years: number[]; rows?: TimeRow[]; unit?: string; note?: string;
  swaps?: { from: string; to: string; km2: number; lon: number; lat: number }[]; labels?: Record<string, string> } | Working)
  & { source?: string; about?: string };

export const TIME_SOURCES: [id: string, label: string, hint: string][] = [
  ["lcdb", "NZ land cover", "New Zealand's Land Cover Database: surveys from 1996, on 200 m squares (New Zealand only; save it by hand once)"],
  ["lc10", "Satellite yearly", "Esri's 10 m land cover, one map a year 2017-2025"],
  ["lcyears", "Satellite since 1992", "ESA's 300 m land cover every four years, 1992-2020 (coarse: good for big changes)"],
  ["osm", "Map drawing", "How much land use people had drawn in OpenStreetMap over the years: mapping effort, not real change"],
];

export const UNITS = { km2: [1, "km²"], ha: [100, "ha"], m2: [1e6, "m²"], ac: [247.105, "acres"] } as const;
export type Unit = keyof typeof UNITS;

export function fmtArea(km2: number, unit: Unit): string {
  const [f, u] = UNITS[unit];
  const v = km2 * f;
  const s = unit === "m2"
    ? v >= 1e9 ? `${(v / 1e9).toFixed(2)} bn` : v >= 1e6 ? `${(v / 1e6).toFixed(1)} m` : Math.round(v).toLocaleString()
    : v >= 100 ? Math.round(v).toLocaleString() : v >= 10 ? v.toFixed(1) : v >= 0.1 ? v.toFixed(2) : v.toPrecision(2);
  return `${s} ${u}`;
}

export function fmtPct(x: number): string {
  const a = Math.abs(x);
  return `${a >= 1 ? x.toFixed(1) : a >= 0.1 ? x.toFixed(2) : a === 0 ? "0" : x.toFixed(3)}%`;
}

export const landUseApi = {
  view: (box: string) => get<ViewResult | Working>("/landuse/view", { box }),
  compare: (lon: number, lat: number) => get<CompareResult>("/landuse/compare", { lon: lon.toFixed(3), lat: lat.toFixed(3) }),
  totals: (entity: string) => get<TotalsResult>(`/landuse/totals/${encodeURIComponent(entity)}`),
  time: (box: string, src: string) => get<TimeResult>("/landuse/time", { box, src }),
  ready: () => get<ReadyStatus>("/landuse/ready"),
};

export type ReadyStatus = { built?: string; pieces?: number; missing?: number; state: "idle" | "working" | "failed";
  done?: number; of?: number; step?: string; error?: string };
