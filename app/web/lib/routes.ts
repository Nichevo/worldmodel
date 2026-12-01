// Routes flown (OpenSky's daily list of every flight): the map layer's choices, and the API's answers.
import { useSyncExternalStore } from "react";
import { get } from "@/lib/api";

// scope: all routes (international ones drawn in their own colour), only domestic, or only international.
export type RouteScope = "all" | "domestic" | "international";
export type RoutesOpts = { days: number; airport: string; min: number; scope: RouteScope };
const KEY = "wm-routes-opts";
let opts: RoutesOpts = { days: 7, airport: "", min: 0.5, scope: "all" };
try {
  const saved = typeof localStorage !== "undefined" ? JSON.parse(localStorage.getItem(KEY) || "null") : null;
  if (saved && typeof saved === "object") opts = { ...opts, ...saved };
} catch { /* defaults */ }
const subs = new Set<() => void>();

export function setRoutesOpts(change: Partial<RoutesOpts>) {
  opts = { ...opts, ...change };
  try { localStorage.setItem(KEY, JSON.stringify(opts)); } catch { /* not kept */ }
  subs.forEach((f) => f());
  // the map's window layers are asked again on this event (WorldMap follow())
  if (typeof window !== "undefined") window.dispatchEvent(new Event("wm-layer-window"));
}
export function useRoutesOpts(): RoutesOpts {
  return useSyncExternalStore((f) => { subs.add(f); return () => subs.delete(f); }, () => opts, () => opts);
}
export function routesQuery(): string {
  const q = new URLSearchParams({ days: String(opts.days), min_per_day: String(opts.min), scope: opts.scope || "all" });
  if (opts.airport) q.set("airport", opts.airport);
  return q.toString();
}

export type RoutePair = {
  a: string; b: string; a_name: string; b_name: string; days: number; per_day: number; change_pct: number | null;
  from_a: number; from_b: number; series: { day: string; flights: number }[];
  airlines: { code: string; name: string; flights: number; share: number }[];
  types: { type: string; flights: number; share: number }[]; hours_utc: number[];
};
export type Destination = { icao: string; iata?: string | null; name: string; country?: string | null; per_day: number; intl?: boolean | null };
export type AirportRoutes = {
  icao: string; name: string; country?: string | null; days: number; scope?: RouteScope; departures_per_day: number; arrivals_per_day: number;
  destinations: Destination[]; top_domestic?: Destination[]; top_international?: Destination[];
  domestic_per_day?: number; international_per_day?: number; domestic_routes?: number; international_routes?: number; long?: number;
  countries: { country: string; per_day: number; share: number }[];
};
export type RouteRow = { a: string; b: string; a_name: string; b_name: string; per_day: number; before: number | null; change_pct: number | null; top_airline: string | null; intl?: boolean | null };
export type RouteTable = { rows: RouteRow[]; days: number; from?: string; to?: string; compare?: string; compare_days?: number; by?: string; scope?: RouteScope; long?: number; status?: RoutesStatus };
export type RoutesStatus = { days: number; first: string | null; last: string | null; busy: boolean; error?: string | null; credits_left?: number | null; round_ended?: number;
  long_days?: number; long_of?: number; long_now?: { day: string; asked: number; of: number } | null };

// The words for each scope, and the colours of domestic and international route lines.
export const SCOPE_WORDS: Record<RouteScope, string> = { all: "domestic and international", domestic: "domestic only", international: "international only" };
export const ROUTE_DOMESTIC = "#1864ab";
export const ROUTE_INTL = "#9c36b5";
export type PlaneFlights = { icao24: string; days: number; note?: string | null;
  flights: { callsign: string | null; from: string | null; to: string | null; from_name: string | null; to_name: string | null; first_seen: number; last_seen: number }[] };

export const routePair = (a: string, b: string, days = 7) => get<RoutePair>(`/routes/pair?a=${a}&b=${b}&days=${days}`);
export const airportRoutes = (code: string, days = 7, scope: RouteScope = "all") =>
  get<AirportRoutes>(`/routes/airport/${encodeURIComponent(code)}?days=${days}&scope=${scope}`);
export const routeTable = (q: { country?: string; days?: number; compare?: string; by?: string; scope?: RouteScope }) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(q)) if (v) p.set(k, String(v));
  return get<RouteTable>(`/routes/table?${p}`);
};
export const routesStatus = () => get<RoutesStatus>("/routes/status");
export const planeFlights = (icao24: string, days = 14) => get<PlaneFlights>(`/live/planes/flights-list/${encodeURIComponent(icao24)}?days=${days}`);
