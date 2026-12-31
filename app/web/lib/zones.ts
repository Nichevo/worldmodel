// My zones (Satellite > Things I watch > My zones): zones you draw, checked from satellite pictures on
// their own timetables, with the pictures and a report kept for every check. Also the refresh timetables.

import { get, send } from "@/lib/api";

export type ZoneGeometry = { type: "Polygon"; coordinates: number[][][] } | { type: "MultiPolygon"; coordinates: number[][][][] };
export type ZoneEvery = "picture" | "daily" | "weekly" | "fortnightly" | "monthly";
export type ZoneChecks = { pictures: boolean; shares: boolean; patches: boolean; finds: boolean; linz: boolean; lidar: boolean; maxar: boolean; radar: boolean; ai: boolean };
export type ZoneAlert = "high" | "all" | "none";
export type ZoneKind = "box" | "shape" | "circle" | "outline" | "file";
export type CheckBrief = { day: string; picture_day: string | null; summary: string | null; confidence: "high" | "medium" | "low" | null; cloudy: boolean };
export type Zone = {
  id: string; name: string; group: string; colour: string; kind: ZoneKind; geometry: ZoneGeometry; every: ZoneEvery; day: string;
  checks: ZoneChecks; alert: ZoneAlert; source: string; added: string; bbox: number[]; centre: [number, number]; km2: number; km: [number, number];
};
export type ZoneRow = Zone & { checked: string | null; picture_day: string | null; error: string | null; next: string; last: CheckBrief | null; folder: string; cloudy_run: number };
export type ZoneList = { zones: ZoneRow[]; working: string | null; queue: string[]; folder: string; attribution: string; max: number };
export type Patch = { letter: string; kind: string; label: string; ha: number; lon: number; lat: number; box: number[]; confidence: "high" | "medium" | "low"; why: string };
export type Shares = { green: number | null; water: number | null; bare: number | null };
export type ZoneCheck = {
  zone: { id: string; name: string; group: string; bbox: number[]; centre: number[]; km2: number; km: number[] }; day: string; checked: string; since: string | null;
  grid: { size: number[]; m: number }; attribution: string; files: Record<string, string>; cloudy: boolean; candidates: number;
  picture?: { id: string; day: string; clear: number; cloud: number; scene_cloud: number | null; metres?: number };
  before?: { day: string | null; check: string };
  radar?: { id?: string; day?: string; metres?: number; error?: string };
  shares?: Shares; shares_before?: Shares; usual?: Partial<Record<keyof Shares, [number, number]>>; usual_years?: ({ year: number; day: string } & Shares)[];
  changed_share?: number; widespread?: string; patches: Patch[];
  finds?: { kind: string; text: string; confidence?: string | null; when?: string | null; open?: string | null }[];
  linz_new?: { title: string; years: string; layer: string }[];
  lidar_new?: { title: string; years: string }[];
  maxar_new?: { id: string; when: string; sat: string; event: string | null; new: boolean; lon: number; lat: number }[];
  ai?: { model?: string; changed?: boolean; words?: string; error?: string };
  confidence: "high" | "medium" | "low" | null; summary: string;
};
export type NewZone = { name: string; geometry?: ZoneGeometry; circle?: { lon: number; lat: number; km: number }; bbox?: number[]; kind?: ZoneKind;
  group?: string; colour?: string; every?: ZoneEvery; day?: string; checks?: Partial<ZoneChecks>; alert?: ZoneAlert; source?: string };

export const EVERY_LABEL: Record<ZoneEvery, string> = { picture: "Every new picture", daily: "Daily", weekly: "Weekly", fortnightly: "Fortnightly", monthly: "Monthly" };
export const CHECK_LABEL: [keyof ZoneChecks, string][] = [
  ["pictures", "Save a picture each check (true colour + plant health)"], ["shares", "Green, water and bare-or-built share"],
  ["patches", "Changed patches (1 ha or more)"], ["finds", "Finds inside: fires, floods, quakes, ships, fighting"],
  ["linz", "New aerial photos cover it (LINZ in NZ, national photos elsewhere)"], ["lidar", "Laser surveys (NZ): trees, ground, buildings and changes between surveys, worked out again when LINZ adds one"], ["maxar", "Maxar/Vantor or Planet disaster pictures or ICEYE radar pictures cover it (all at first, then new releases)"], ["radar", "Radar when cloudy 3 checks running"], ["ai", "Local AI note on what changed"]];
export const ALERT_LABEL: Record<ZoneAlert, string> = { high: "High confidence changes only (Briefing)", all: "Every possible change (Briefing)", none: "Never (just keep the reports)" };
export const DAY_LABEL: Record<string, string> = { mon: "Mon", tue: "Tue", wed: "Wed", thu: "Thu", fri: "Fri", sat: "Sat", sun: "Sun" };
export const CHANGE_COLOUR: Record<string, string> = { green_to_bare: "#c2410c", bare_to_green: "#15803d", water_new: "#1d4ed8", water_gone: "#a16207" };

export const zoneList = () => get<ZoneList>("/watch/zones");
export const addZone = (z: NewZone, check = true) => send<Zone>("POST", `/watch/zones${check ? "" : "?check=false"}`, z);
export const updateZone = (id: string, change: Partial<NewZone>) => send<Zone>("PUT", `/watch/zones/${id}`, change);
export const removeZone = (id: string) => send<{ removed: boolean; folder: string; note: string }>("DELETE", `/watch/zones/${id}`);
export const checkZone = (id: string) => send<{ started: boolean }>("POST", `/watch/zones/${id}/check`);
export const checkAllZones = () => send<{ started: boolean }>("POST", "/watch/zones/check-all");
export const zoneChecks = (id: string) => get<{ zone: Zone; checks: CheckBrief[]; state: Record<string, unknown>; folder: string }>(`/watch/zones/${id}/checks`);
export const zoneCheck = (id: string, day: string) => get<ZoneCheck>(`/watch/zones/${id}/checks/${day}`);
export const zoneFile = (id: string, day: string, name: string) => `/api/v1/watch/zones/${id}/checks/${day}/${name}`;
export const openZoneFolder = (id: string, day?: string) => send<{ opened: boolean; folder: string; error?: string }>("POST", `/watch/zones/${id}/open-folder${day ? `?day=${day}` : ""}`);
export const importZones = (text: string, preview: boolean, group = "Imported") =>
  send<{ found?: { name: string; km2: number }[]; added?: Zone[]; problems?: string[] }>("POST", "/watch/zones-import", { text, preview, group });
export const zonesExportUrl = (format: "geojson" | "kml") => `/api/v1/watch/zones-export?format=${format}`;
export const zonesMonthUrl = (month?: string) => `/api/v1/watch/zones-month?page=true${month ? `&month=${month}` : ""}`;

// ----------------------------------------------------------------------------- refresh timetables
export type Timetable = { id: string; label: string; what: string; every: string; at: string; day: string; every_label: string; last: string | null;
  result: string | null; next: string | null; sources: string[]; source_names: string[]; movable: boolean };
export type Timetables = { on: boolean; hidden: boolean; schedule_on: boolean; groups: Timetable[]; moved: Record<string, string>;
  every: { id: string; label: string }[]; known: boolean; source_groups: string[] };
export const timetables = () => get<Timetables>("/timetables");
export const setTimetable = (group: string, change: { every?: string; at?: string; day?: string }) => send<Timetables>("PUT", "/timetables", { group, ...change });
export const moveSource = (source: string, to: string | null) => send<Timetables>("PUT", "/timetables", { source, to });
export const runTimetable = (group: string) => send<{ started: boolean }>("POST", `/timetables/${group}/run`);

// ----------------------------------------------------------------------------- shapes
export const ringsOf = (g: ZoneGeometry): number[][][] => (g.type === "Polygon" ? [g.coordinates[0]] : g.coordinates.map((p) => p[0]));
export function areaKm2(ring: number[][]): number {
  if (ring.length < 3) return 0;
  const lat0 = ring.reduce((a, p) => a + p[1], 0) / ring.length;
  const k = 111.32 * Math.cos((lat0 * Math.PI) / 180);
  let a = 0;
  for (let i = 0; i < ring.length; i++) {
    const [x1, y1] = ring[i], [x2, y2] = ring[(i + 1) % ring.length];
    a += x1 * k * y2 * 110.574 - x2 * k * y1 * 110.574;
  }
  return Math.abs(a) / 2;
}
export function circleRing(lon: number, lat: number, km: number, n = 64): number[][] {
  const out: number[][] = [];
  for (let i = 0; i < n; i++) {
    const a = (2 * Math.PI * i) / n;
    out.push([lon + (km * Math.sin(a)) / (111.32 * Math.max(0.05, Math.cos((lat * Math.PI) / 180))), lat + (km * Math.cos(a)) / 110.574]);
  }
  out.push(out[0]);
  return out;
}
export const kmBetween = (a: number[], b: number[]) => {
  const r = Math.PI / 180;
  const h = Math.sin(((b[1] - a[1]) * r) / 2) ** 2 + Math.cos(a[1] * r) * Math.cos(b[1] * r) * Math.sin(((b[0] - a[0]) * r) / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(h));
};
export const pct = (v: number | null | undefined) => (v == null ? "–" : v >= 0.1 ? `${Math.round(v * 100)}%` : `${(v * 100).toFixed(1)}%`);
