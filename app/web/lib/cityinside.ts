// Inside a city: its suburbs and census figures, its counting places set against their own averages,
// and the camera counting trial (API /cities/{id}/inside, /suburbs, /cities/inside/place/{id}, /camtrial).

import type * as maplibregl from "maplibre-gl";
import { get, send } from "@/lib/api";

export type Measure = { name: string; unit: string; decimals: number; about: string };

export type SuburbProps = { id: string; name: string; lat: number; lon: number; land_km2?: number } & Record<string, number | string | null | undefined>;

export type Suburbs = {
  city_id: string; country: string; radius_km: number; fetched_at: number; source: string; level: string;
  measures: Record<string, Measure>; city: Record<string, number | null>;
  features: { type: "Feature"; properties: SuburbProps; geometry: GeoJSON.Geometry }[];
};

export type Place = {
  id: string; name: string | null; about?: string | null; kind: "road" | "camera"; lat: number; lon: number; unit: string;
  source: string; hourly: boolean; image?: string | null; days: number; average: number | null;
  weekday?: (number | null)[]; weekend?: (number | null)[]; peak_hour?: number | null; am_pm?: "am" | "pm" | "even" | null;
  by_weekday?: (number | null)[];
};

export type Cell = { pct: number | null; v: number | null; odd: boolean };
export type QuietRow = { from: number; to: number; pct: number | null; held: number; of: number };
export type PlaceDetail = Place & { rows?: { day: string; label: string; cells: Cell[] }[]; quiet: QuietRow[] };

export type TrialUse = { pictures?: number; failed?: number; bytes_down?: number; count_seconds?: number; model_bytes?: number;
  model_load_s?: number; disk_bytes?: number };
export type Trial = {
  state: "none" | "running" | "done" | "stopped" | "failed"; city_id?: string; city?: string; started?: number; ends?: number;
  every_min?: number; error?: string; last_round?: number; finished?: number; stopped?: number; running?: boolean;
  used?: TrialUse; cameras?: { id: string; name: string | null; about?: string | null; lat: number; lon: number }[];
};

export type Inside = {
  city: { city_id: string; name: string; country: string | null; country_id: string; lat: number; lon: number; population: number | null; timezone: string | null };
  radius_km: number; suburbs_covered: boolean; suburbs_on: boolean; trial: Trial;
  trial_settings: { cam_trial_cameras?: number; cam_trial_hours?: number; cam_trial_every_min?: number };
  activity: { hours: number[]; places: Place[]; hourly_count: number; curve: { weekday: (number | null)[]; weekend: (number | null)[] };
    suburb_place: Record<string, string> };
};

export const insideApi = {
  inside: (id: string) => get<Inside>(`/cities/${encodeURIComponent(id)}/inside`),
  suburbs: (id: string, fresh = false) => get<Suburbs>(`/cities/${encodeURIComponent(id)}/suburbs`, fresh ? { fresh: "true" } : {}),
  place: (pid: string, q: { need?: number; start?: number; end?: number; weekend?: boolean } = {}) =>
    get<PlaceDetail>(`/cities/inside/place/${pid}`, { need: q.need, start: q.start, end: q.end, weekend: q.weekend ? "true" : undefined }),
  trial: () => get<Trial>("/camtrial"),
  skyline: (id: string) => get<{ state?: "working" | "failed" | "off"; error?: string; retry_in?: number; features?: GeoJSON.Feature[] }>(`/cities/${encodeURIComponent(id)}/skyline`),
  buildings: () => get<{ url: string | null; release?: string | null; note?: string | null }>("/cities/inside/buildings"),
  startTrial: (id: string) => send<Trial>("POST", `/cities/${encodeURIComponent(id)}/camtrial`),
  stopTrial: () => send<Trial>("POST", "/camtrial/stop"),
};

export const trialPicture = (cam: string, hour?: number) =>
  `/api/v1/camtrial/picture?cam=${encodeURIComponent(cam)}${hour !== undefined ? `&hour=${String(hour).padStart(2, "0")}` : ""}`;

export const FIRST_HOUR = 6;
export const LAST_HOUR = 21;
export const hourText = (h: number) => `${String(h).padStart(2, "0")}:00`;

// Busier (red) or quieter (blue) than the place usually is, in per cent against its own daytime average.
const BUSY_STOPS: [number, string][] = [[-60, "#2b6cb0"], [-30, "#63a4d8"], [-10, "#9fb3c8"], [10, "#c8b48a"], [30, "#f08c3c"], [60, "#e8423f"], [100, "#ff2d6f"]];

export function busyColour(pct: number | null | undefined): string {
  if (pct === null || pct === undefined || !Number.isFinite(pct)) return "#5b6270";
  if (pct <= BUSY_STOPS[0][0]) return BUSY_STOPS[0][1];
  for (let i = 1; i < BUSY_STOPS.length; i++) {
    if (pct <= BUSY_STOPS[i][0]) return BUSY_STOPS[i][1];
  }
  return BUSY_STOPS[BUSY_STOPS.length - 1][1];
}

export const BUSY_KEY: [string, string][] = [["much quieter", BUSY_STOPS[0][1]], ["quieter", BUSY_STOPS[1][1]], ["usual", BUSY_STOPS[3][1]],
  ["busier", BUSY_STOPS[4][1]], ["much busier", BUSY_STOPS[5][1]]];

export const busyExpression = (stops = BUSY_STOPS) => {
  const e: unknown[] = ["step", ["coalesce", ["get", "pct"], 0], stops[0][1]];
  for (let i = 1; i < stops.length; i++) e.push(stops[i - 1][0], stops[i][1]);
  return ["case", ["==", ["typeof", ["get", "pct"]], "number"], e, "#5b6270"];
};

// The peak hour as a colour: morning (blue) to evening (orange).
export const PEAK_COLOURS: [number, string][] = [[6, "#4dabf7"], [9, "#74c0fc"], [11, "#c0eb75"], [13, "#ffd43b"], [15, "#ffa94d"], [17, "#ff6b6b"], [19, "#cc5de8"]];
export function peakColour(h: number | null | undefined): string {
  if (h === null || h === undefined) return "#5b6270";
  let c = PEAK_COLOURS[0][1];
  for (const [at, col] of PEAK_COLOURS) if (h >= at) c = col;
  return c;
}
export const AMPM_COLOURS: Record<string, string> = { am: "#4dabf7", pm: "#ff922b", even: "#adb5bd" };

// A colour ramp for a census figure across the city's suburbs (quantile breaks): red for the lowest seventh of
// suburbs through yellow to green for the highest; turned round for figures where more is worse.
export const RAMP = ["#d7301f", "#f46d43", "#fdae61", "#fee08b", "#d9ef8b", "#91cf60", "#1a9850"];
export const MORE_IS_WORSE = new Set(["unemployed", "damp"]);
export const rampFor = (measure: string) => (MORE_IS_WORSE.has(measure) ? [...RAMP].reverse() : RAMP);

// Building kinds, from Overture Maps' subtype and class (mostly OpenStreetMap's building tags).
export const BUILDING_KINDS: [string, string, string[], string[]][] = [
  // [label, colour, classes, subtypes]
  ["Houses", "#e8b86d", ["house", "detached", "semidetached_house", "terrace", "bungalow", "static_caravan", "cabin", "farm", "hut"], []],
  ["Flats", "#ff922b", ["apartments", "dormitory", "residential"], ["residential"]],
  ["Shops", "#f06595", ["retail", "supermarket", "kiosk", "shop"], []],
  ["Offices", "#4dabf7", ["office", "commercial", "hotel"], ["commercial"]],
  ["Industry", "#9775fa", ["industrial", "warehouse", "factory", "manufacture", "storage_tank", "silo"], ["industrial", "agricultural"]],
  ["Schools", "#51cf66", ["school", "university", "college", "kindergarten"], ["education"]],
  ["Health", "#ff6b6b", ["hospital", "clinic"], ["medical"]],
  ["Community", "#ffd43b", ["church", "chapel", "cathedral", "mosque", "temple", "synagogue", "civic", "public", "government", "fire_station", "police", "library", "sports_hall", "stadium"], ["civic", "religious", "entertainment", "military"]],
  ["Transport and parking", "#99a3b3", ["parking", "garage", "garages", "carport", "train_station", "transportation", "hangar"], ["transportation"]],
  ["Sheds and other", "#6c7480", ["shed", "roof", "greenhouse", "service"], ["outbuilding", "service"]],
];

export function buildingColour(dark: boolean): maplibregl.ExpressionSpecification {
  const e: unknown[] = ["case"];
  for (const [, colour, classes] of BUILDING_KINDS) if (classes.length) e.push(["in", ["coalesce", ["get", "class"], ""], ["literal", classes]], colour);
  for (const [, colour, , subtypes] of BUILDING_KINDS) if (subtypes.length) e.push(["in", ["coalesce", ["get", "subtype"], ""], ["literal", subtypes]], colour);
  e.push(dark ? "#4a5263" : "#cfcac2");
  return e as maplibregl.ExpressionSpecification;
}

export function breaks(values: number[], n = RAMP.length): number[] {
  const v = values.filter((x) => Number.isFinite(x)).sort((a, b) => a - b);
  if (!v.length) return [];
  const out: number[] = [];
  for (let i = 1; i < n; i++) out.push(v[Math.min(v.length - 1, Math.floor((i * v.length) / n))]);
  return out;
}

// Where the sun is (degrees above the horizon, and compass bearing) for a local clock hour today, close
// enough to light the buildings: local time is taken as sun time, so it can be out by up to an hour.
export function sunAt(hour: number, lat: number, day = new Date()): { altitude: number; azimuth: number } {
  const rad = Math.PI / 180;
  const start = Date.UTC(day.getUTCFullYear(), 0, 0);
  const n = Math.floor((day.getTime() - start) / 86400000);
  const decl = -23.44 * Math.cos(((2 * Math.PI) / 365) * (n + 10));
  const ha = (hour - 12) * 15;
  const sinAlt = Math.sin(lat * rad) * Math.sin(decl * rad) + Math.cos(lat * rad) * Math.cos(decl * rad) * Math.cos(ha * rad);
  const alt = Math.asin(Math.max(-1, Math.min(1, sinAlt)));
  const cosAz = (Math.sin(decl * rad) - Math.sin(alt) * Math.sin(lat * rad)) / (Math.cos(alt) * Math.cos(lat * rad) || 1e-9);
  let az = Math.acos(Math.max(-1, Math.min(1, cosAz))) / rad;
  if (ha > 0) az = 360 - az;
  return { altitude: alt / rad, azimuth: az };
}

export const pctText = (p: number | null | undefined) => (p === null || p === undefined ? "no figure" : p === 0 ? "as usual" : `${p > 0 ? "+" : ""}${p}%`);

export function bytesText(b: number | undefined | null): string {
  if (!b) return "0 MB";
  if (b < 1e6) return `${Math.round(b / 1e3)} kB`;
  if (b < 1e9) return `${(b / 1e6).toFixed(1)} MB`;
  return `${(b / 1e9).toFixed(2)} GB`;
}

// A place's per cent at a shown hour, on weekdays or at the weekend.
export function placeAt(p: Place, hour: number, weekend: boolean): number | null {
  const prof = weekend ? p.weekend : p.weekday;
  return prof?.[hour - FIRST_HOUR] ?? null;
}
