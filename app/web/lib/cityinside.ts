// Inside a city: its suburbs and census figures, its counting places set against their own averages, its main
// roads' live speeds, and the vehicles counted in its cameras (API /cities/{id}/inside, /suburbs, /roads, /camcounts,
// /cities/inside/place/{id}, /camtrial).

import type * as maplibregl from "maplibre-gl";
import type { CameraProps } from "@/components/CameraView";
import { get, send } from "@/lib/api";

export type Measure = { name: string; unit: string; decimals: number; about: string };

export type SuburbProps = { id: string; name: string; lat: number; lon: number; land_km2?: number } & Record<string, number | string | null | undefined>;

export type Suburbs = {
  city_id: string; country: string; radius_km: number; fetched_at: number; source: string; level: string;
  measures: Record<string, Measure>; city: Record<string, number | null>;
  features: { type: "Feature"; properties: SuburbProps; geometry: GeoJSON.Geometry }[];
};

export type Place = {
  id: string; name: string | null; about?: string | null; kind: "road" | "camera" | "speed"; lat: number; lon: number; unit: string;
  source: string; hourly: boolean; image?: string | null; days: number; average: number | null;
  weekday?: (number | null)[]; weekend?: (number | null)[]; peak_hour?: number | null; am_pm?: "am" | "pm" | "even" | null;
  by_weekday?: (number | null)[];
  counted?: boolean;                                    // a camera whose vehicles are counted here (else only its picture)
  missed?: "down" | "failed" | "unclear" | null;        // why the last round has no count for it: NZTA's notice, not read, or spoiled by rain or mist
  unclear_pct?: number | null;                          // the share of its pictures left out for that
  yearly?: (number | null)[]; year?: number | null;     // NZTA's yearly averages, oldest first, and the last one's year
  // a stretch of road with a live speed: km/h now, at full speed, and by hour
  // of the kind of week shown
  week?: WeekKind; full?: number; now?: number | null; now_at?: number | null; km?: number; weekday_speed?: (number | null)[]; weekend_speed?: (number | null)[];
};

// The kinds of week the roads' usual speeds are kept for, and what the app is doing about today.
export type WeekKind = "term" | "holidays" | "christmas";
export type Week = { id: WeekKind; name: string; done: number; of: number; days: number; now: boolean; again: string | null; next: string | null };
export type RoadCheck = { t: number; area: string; share: number; pct: number; odd: boolean };
export type RoadsToday = { week: WeekKind; state: "learning" | "checking" | "odd" | "holiday"; reason: string | null; checks: RoadCheck[]; a_day: number };
export const WEEK_LABEL: Record<WeekKind, string> = { term: "Term time", holidays: "School holidays", christmas: "Christmas break" };
export const IN_WEEK: Record<WeekKind, string> = { term: "in term time", holidays: "in the school holidays", christmas: "in the Christmas break" };

export type RoadProps = { id: string; name: string; km: number; full: number; now: number | null;
  vehicles: number | null; counters: number; year: number | null;   // on an average day, this way: the middle of so many NZTA counters along it
  cams: string[] };                                                  // the counted cameras along it (their place ids)
export type RoadsBy = "speed" | "vehicles" | "cameras";
export type Roads = {
  state: "on" | "off" | "none"; at?: number | null; source?: string; link?: string; every_min?: number; today?: RoadsToday; weeks?: Week[];
  used?: { at?: number | null; since?: number | null; readings?: number | null; bytes_down?: number | null; error?: string | null; disk_bytes?: number };
  features: { type: "Feature"; geometry: GeoJSON.MultiLineString; properties: RoadProps }[];
};

export type Cell = { pct: number | null; v: number | null; odd: boolean };
export type QuietRow = { from: number; to: number; pct: number | null; held: number; of: number };
export type PlaceDetail = Place & { rows?: { day: string; label: string; cells: Cell[] }[]; quiet: QuietRow[] };

export type TrialUse = { pictures?: number; failed?: number; bytes_down?: number; count_seconds?: number; model_bytes?: number;
  model_load_s?: number; disk_bytes?: number };
export type Trial = {
  state: "none" | "running" | "done" | "stopped" | "failed"; city_id?: string; city?: string; started?: number; ends?: number;
  every_min?: number; way?: "close" | "quick"; dark?: boolean; error?: string; last_round?: number; finished?: number; stopped?: number; running?: boolean;
  used?: TrialUse; cameras?: { id: string; name: string | null; about?: string | null; lat: number; lon: number }[];
};

// Counting in all of a city's cameras: like the roads' speeds, a week of each kind learned, then random checks.
export type CountsToday = Omit<RoadsToday, "checks"> & { checks: { t: number; pct: number; cameras: number; odd: boolean }[] };
export type DayCost = { rounds: number; pictures: number; minutes: number };
export type Counts = {
  state: "none" | "on" | "off"; allowed?: boolean; cameras: number; started?: number; dark?: boolean; round?: { done: number; of: number } | null;
  today?: CountsToday; weeks?: Week[]; curves?: Partial<Record<WeekKind, { weekday: (number | null)[]; weekend: (number | null)[] }>>;
  cost?: { every_min: number; learn: DayCost; check: DayCost };
  used?: { at?: number | null; since?: number | null; readings?: number | null; pictures?: number | null; failed?: number | null; bytes_down?: number | null;
    count_seconds?: number | null; error?: string | null; disk_bytes?: number;
    unclear?: number; unclear_last?: number };   // pictures left out for rain or mist: in all, and of the last round
};

export type Inside = {
  city: { city_id: string; name: string; country: string | null; country_id: string; lat: number; lon: number; population: number | null; timezone: string | null };
  radius_km: number; suburbs_covered: boolean; suburbs_on: boolean; trial: Trial; counting: boolean;   // counting: every camera's vehicles, started here
  trial_settings: { cam_trial_cameras?: number; cam_trial_hours?: number; cam_trial_every_min?: number; cam_trial_close?: boolean };
  activity: { hours: number[]; places: Place[]; hourly_count: number; curve_of?: "speed" | "count"; curve: { weekday: (number | null)[]; weekend: (number | null)[] };
    week?: WeekKind | null; week_curves?: Partial<Record<WeekKind, { weekday: (number | null)[]; weekend: (number | null)[] }>>;
    camera_weeks?: Partial<Record<WeekKind, { weekday: boolean[]; weekend: boolean[] }>>;   // the hours the cameras have counts for
    suburb_place: Record<string, string> };
};

// The main map's Cameras layer round this city, without the road cameras that are counting places already.
export type Webcam = { id: string; lat: number; lon: number; cam: CameraProps };
export const webId = (id: string) => `web:${id}`;
export const isRoadCam = (w: Webcam) => (w.cam.kind ?? "traffic") === "traffic";

async function webcams(lat: number, lon: number, km: number): Promise<{ cams: Webcam[]; retry_in?: number }> {
  const dLat = km / 110.95, dLon = km / (111.32 * Math.cos((lat * Math.PI) / 180));
  const r = await get<{ features?: { properties: CameraProps; geometry: { coordinates: [number, number] } }[]; retry_in?: number }>("/live/cameras",
    { west: lon - dLon, south: lat - dLat, east: lon + dLon, north: lat + dLat });
  return { retry_in: r.retry_in, cams: (r.features ?? []).filter((f) => !f.properties.offline && Math.hypot((f.geometry.coordinates[0] - lon) / dLon, (f.geometry.coordinates[1] - lat) / dLat) <= 1).map((f) => {
    const [x, y] = f.geometry.coordinates;
    return { id: webId(f.properties.id), lon: x, lat: y, cam: f.properties };
  }) };
}

export const insideApi = {
  webcams,
  inside: (id: string, week?: WeekKind | null) => get<Inside>(`/cities/${encodeURIComponent(id)}/inside`, week ? { week } : {}),
  suburbs: (id: string, fresh = false) => get<Suburbs>(`/cities/${encodeURIComponent(id)}/suburbs`, fresh ? { fresh: "true" } : {}),
  roads: (id: string) => get<Roads>(`/cities/${encodeURIComponent(id)}/roads`),
  place: (pid: string, q: { need?: number; start?: number; end?: number; weekend?: boolean; week?: WeekKind | null } = {}) =>
    get<PlaceDetail>(`/cities/inside/place/${pid}`, { need: q.need, start: q.start, end: q.end, weekend: q.weekend ? "true" : undefined, week: q.week ?? undefined }),
  trial: () => get<Trial>("/camtrial"),
  counts: (id: string) => get<Counts>(`/cities/${encodeURIComponent(id)}/camcounts`),
  startCounts: (id: string) => send<Counts>("POST", `/cities/${encodeURIComponent(id)}/camcounts`),
  stopCounts: (id: string) => send<Counts>("POST", `/cities/${encodeURIComponent(id)}/camcounts/stop`),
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

// A road's speed against its full speed, green (full speed) to dark red (crawling).
const SLOW_STOPS: [number, string, string][] = [[0.9, "#2fb36b", "full speed"], [0.75, "#b9cf3f", "a little slower"], [0.6, "#f59f2f", "slow"],
  [0.4, "#e8423f", "very slow"], [0, "#a3125a", "crawling"]];
export const SLOW_KEY: [string, string][] = SLOW_STOPS.map(([, c, t]) => [t, c]);
export function slowColour(speed: number | null | undefined, full: number | null | undefined): string {
  if (!speed || !full) return "#5b6270";
  return (SLOW_STOPS.find(([from]) => speed / full >= from) ?? SLOW_STOPS[SLOW_STOPS.length - 1])[1];
}

// Vehicles one way on an average day, the same steps for every city so that they can be set side by side.
const LOAD_STOPS: [number, string, string][] = [[65_000, "#a3125a", "65,000 and up"], [45_000, "#e8423f", "45,000 to 65,000"], [25_000, "#f59f2f", "25,000 to 45,000"],
  [10_000, "#b9cf3f", "10,000 to 25,000"], [0, "#2fb36b", "under 10,000"]];
export const LOAD_KEY: [string, string][] = LOAD_STOPS.map(([, c, t]): [string, string] => [t, c]).reverse();
export const loadColour = (v: number | null | undefined) => (v ? (LOAD_STOPS.find(([from]) => v >= from) ?? LOAD_STOPS[LOAD_STOPS.length - 1])[1] : "#5b6270");

// How busy the cameras along a road are at an hour, each against its own average.
export function camerasPct(cams: string[], at: (id: string) => number | null | undefined): number | null {
  const got = cams.map(at).filter((v): v is number => typeof v === "number");
  return got.length ? Math.round(got.reduce((t, v) => t + v, 0) / got.length) : null;
}

// How much longer driving all these roads takes than at full speed, in per cent.
export function slower(roads: { km: number; full: number; speed: number | null }[]): number | null {
  const got = roads.filter((r) => r.speed && r.full && r.km);
  if (!got.length) return null;
  const sum = (f: (r: (typeof got)[number]) => number) => got.reduce((t, r) => t + f(r), 0);
  return Math.round(100 * (sum((r) => r.km / (r.speed ?? 1)) / sum((r) => r.km / r.full) - 1));
}
export const slowerColour = (pct: number | null | undefined) => (pct === null || pct === undefined ? "#5b6270" : slowColour(1 / (1 + Math.max(0, pct) / 100), 1));
export const slowerText = (pct: number | null | undefined) => (pct === null || pct === undefined ? "no figure yet" : pct <= 0 ? "no longer" : `${pct}% longer`);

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

// A road's usual speed (km/h) at a shown hour.
export const speedAt = (p: Place, hour: number, weekend: boolean): number | null =>
  (weekend ? p.weekend_speed : p.weekday_speed)?.[hour - FIRST_HOUR] ?? null;
