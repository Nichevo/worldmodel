// Routes flown (OpenSky's daily list of every flight): the map layer's choices, and the API's answers.
import { useSyncExternalStore } from "react";
import { get } from "@/lib/api";

export type RoutesOpts = { days: number; airport: string; min: number };
const KEY = "wm-routes-opts";
let opts: RoutesOpts = { days: 7, airport: "", min: 0.5 };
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
  const q = new URLSearchParams({ days: String(opts.days), min_per_day: String(opts.min) });
  if (opts.airport) q.set("airport", opts.airport);
  return q.toString();
}

export type RoutePair = {
  a: string; b: string; a_name: string; b_name: string; days: number; per_day: number; change_pct: number | null;
  from_a: number; from_b: number; series: { day: string; flights: number }[];
  airlines: { code: string; name: string; flights: number; share: number }[];
  types: { type: string; flights: number; share: number }[]; hours_utc: number[];
};
export type AirportRoutes = {
  icao: string; name: string; days: number; departures_per_day: number; arrivals_per_day: number;
  destinations: { icao: string; iata?: string | null; name: string; country?: string | null; per_day: number }[];
  countries: { country: string; per_day: number; share: number }[];
};
export type RouteRow = { a: string; b: string; a_name: string; b_name: string; per_day: number; before: number | null; change_pct: number | null; top_airline: string | null };
export type RouteTable = { rows: RouteRow[]; days: number; from?: string; to?: string; compare?: string; compare_days?: number; by?: string; status?: RoutesStatus };
export type RoutesStatus = { days: number; first: string | null; last: string | null; busy: boolean; error?: string | null; credits_left?: number | null; round_ended?: number };
export type PlaneFlights = { icao24: string; days: number; note?: string | null;
  flights: { callsign: string | null; from: string | null; to: string | null; from_name: string | null; to_name: string | null; first_seen: number; last_seen: number }[] };

export const routePair = (a: string, b: string, days = 7) => get<RoutePair>(`/routes/pair?a=${a}&b=${b}&days=${days}`);
export const airportRoutes = (code: string, days = 7) => get<AirportRoutes>(`/routes/airport/${encodeURIComponent(code)}?days=${days}`);
export const routeTable = (q: { country?: string; days?: number; compare?: string; by?: string }) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(q)) if (v) p.set(k, String(v));
  return get<RouteTable>(`/routes/table?${p}`);
};
export const routesStatus = () => get<RoutesStatus>("/routes/status");
export const planeFlights = (icao24: string, days = 14) => get<PlaneFlights>(`/live/planes/flights-list/${encodeURIComponent(icao24)}?days=${days}`);
