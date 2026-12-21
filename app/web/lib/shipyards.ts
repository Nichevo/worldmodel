// Shipyards (Sectors > Shipyards, the Shipyards map layer, Satellite > Things I watch > Shipyards):
// who builds the world's ships, and the big yards' hulls afloat counted from radar each month.

import { get, send } from "@/lib/api";

export type YearTable = { years: number[]; last: number | null; world: Record<string, number>;
  rows: { id: string; name: string; colour: string; last: number | null; share: number | null; five_before: number | null; years: Record<string, number> }[] };
export type MonthlySeries = { id: string; source: string; name: string; unit: string; series: { id: string; name: string; points: [string, number][] }[] };
export type MiitYear = { year: number; completed: number; completed_share?: number; ordered: number; ordered_share?: number; on_order: number; on_order_share?: number; url?: string };
export type TypedYard = { id: string; name: string; c: string; owner?: string; builds: string; navy?: boolean; lat: number; lon: number; colour: string };
export type ShipyardSector = { built: YearTable; recycled: YearTable; monthly: MonthlySeries[]; china_miit: MiitYear[]; yards: TypedYard[];
  colours: Record<string, string>; sources: string[] };

export type YardRow = { id: string; name: string; country?: string; lon: number; lat: number; owner?: string; builds?: string; navy?: boolean; docks?: string;
  typed: boolean; ha?: number; osm?: string; box: number[]; colour: string; checks: number; last_check?: string | null; next?: string | null; error?: string | null;
  hulls?: number | null; new?: number | null; gone?: number | null; series: { day: string; hulls: number }[]; events: number; ships: number };
export type YardList = { yards: YardRow[]; working: string | null; folder: string; on: boolean; every: string; hit_rate: { right: number; wrong: number }; attribution: string };
export type YardEvent = { id: string; kind: "in" | "out"; day: string; lon: number; lat: number; m: number; what: string; mark?: "right" | "wrong" | null };
export type YardShip = { mmsi: number; name?: string | null; kind?: number | null; length?: number | null; first_seen: string };
export type YardDetail = { yard: YardRow; checks: { day: string; hulls: number; mask_ready: boolean; new?: number; gone?: number; scene: string; files: string[] }[];
  events: YardEvent[]; ships: YardShip[]; last_check?: string | null; error?: string | null; next?: string | null; folder: string; attribution: string };

export const shipyardSector = () => get<ShipyardSector>("/sectors/shipyards");
export const yardList = () => get<YardList>("/watch/shipyards");
export const yardDetail = (id: string) => get<YardDetail>(`/watch/shipyards/${id}`);
export const markYard = (id: string, event: string, said: "right" | "wrong" | "") =>
  send<{ marks: Record<string, string>; hit_rate: { right: number; wrong: number } }>("POST", `/watch/shipyards/${id}/mark`, { event, said });
export const checkYard = (id: string) => send<{ started: boolean }>("POST", `/watch/shipyards/${id}/check`, {});
export const yardFile = (id: string, day: string, name: string) => `/api/v1/watch/shipyards/${id}/checks/${day}/${name}`;

export const gt = (v: number | null | undefined) => (v == null ? "–" : v >= 1e6 ? `${(v / 1e6).toFixed(1)} m GT` : v >= 1e3 ? `${Math.round(v / 1e3)} k GT` : `${Math.round(v)} GT`);
