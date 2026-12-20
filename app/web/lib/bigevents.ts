// Big events (Events > Big events and the event screen /event?id=): quakes, cyclones, floods, fires and
// eruptions gathered into one screen and checked again on a slowing timetable, every check kept.

import { get, send } from "@/lib/api";
import type { EventPicture, Inside } from "@/lib/watches";

export type Kind = "EQ" | "TC" | "FL" | "WF" | "VO" | "TS" | "DR" | "OT";
export const KIND_NAME: Record<Kind, string> = { EQ: "Earthquake", TC: "Cyclone", FL: "Flood", WF: "Wildfire", VO: "Volcano", TS: "Tsunami", DR: "Drought", OT: "Other" };
export const KIND_COLOUR: Record<Kind, string> = { EQ: "#c2410c", TC: "#1d4ed8", FL: "#0891b2", WF: "#b91c1c", VO: "#7c3aed", TS: "#0f766e", DR: "#a16207", OT: "#475569" };
// ShakeMap's colours for each level of shaking
export const MMI_COLOUR: Record<number, string> = { 1: "#ffffff", 2: "#bfccff", 3: "#a0e6ff", 4: "#80ffff", 5: "#7aff93", 6: "#ffff00", 7: "#ffc800", 8: "#ff9100", 9: "#ff0000", 10: "#c80000" };
export const ALERT_COLOUR: Record<string, string> = { green: "#2f9e44", yellow: "#f2c200", orange: "#f08c00", red: "#c92a2a" };

export type Range = { min: number; max: number; p: number };
export type Bin = Range & { colour?: string };
export type Exposure = { mmi: number; roman: string; words: string; people: number };
export type Window = { window: string; start: string; end: string; chances: { mag: number; p: number; median: number | null; low: number | null; high: number | null }[] };
export type Official = {
  source?: string; id?: string; mag?: number | null; mag_type?: string; depth_km?: number | null; lon?: number; lat?: number; time?: string; place?: string;
  title?: string; alert?: string | null; felt?: number | null; felt_mmi?: number | null; mmi?: number | null; max_mmi?: number | null; tsunami?: boolean;
  status?: string; page?: string;
  pager?: { deaths?: Bin[]; cost_musd?: Bin[]; deaths_alert?: string; cost_alert?: string; deaths_likely?: Range | null; cost_likely?: Range | null;
    exposure?: Exposure[]; by_country?: { iso2: string; strong: number }[]; past?: { time: string; mag: number; deaths: number | null; km: number; mmi: number; country: string }[] };
  shaking?: GeoJSON.FeatureCollection | null;
  aftershock_forecast?: { made: string; next: string | null; windows: Window[]; seen: { mag: number; count: number }[] } | null;
  aftershocks?: { id: string; time: string; mag: number; lon: number; lat: number }[];
  ground_failure?: boolean; finite_fault?: boolean;
};
export type NewsHit = { key: string; source: string; outlet: string | null; date: string; time?: string | null; headline: string; url?: string | null;
  image?: string | null; topic?: string | null; opened_it?: boolean; lang?: string | null };
export type SavedPic = { file: string; side: "before" | "after"; id: string; when: string; label: string; km: number };
export type Waiting = { what: string; done: boolean; when?: string | null; due?: string | null; note?: string };
export type Past = { count: number; deaths: number; first: number | null; worst: { year: number | null; title: string; deaths: number | null; size: number | null; km: number }[] };
// A cyclone's path from GDACS (from JTWC or NOAA's hurricane centre): the track (past and forecast), its points in time,
// the forecast cone and the areas its winds reached.
export type Storm = {
  name?: string; source?: string; from?: string; to?: string; severity?: string; alert?: string | null; page?: string; modified?: string; fetched?: string;
  track: GeoJSON.FeatureCollection; points: GeoJSON.FeatureCollection; cone: GeoJSON.FeatureCollection | null; wind: GeoJSON.FeatureCollection;
};
export const STORM_WIND: { level: string; colour: string; label: string }[] = [
  { level: "green", colour: "#2f9e44", label: "60 km/h winds" }, { level: "orange", colour: "#f08c00", label: "90 km/h" }, { level: "red", colour: "#c92a2a", label: "120 km/h" },
];
export type Snapshot = {
  at: string; notes: string[]; official: Official; geonet?: { felt?: number; page?: string; mmi?: number | null };
  gdacs?: { alert?: string; severity?: string; page?: string; name?: string; when?: string; to?: string }; storm?: Storm | null;
  news: NewsHit[]; ems?: { code: string; name: string; when: string; page: string }[]; pictures?: EventPicture[]; pair?: [string, string] | null;
  saved_pics?: SavedPic[]; maxar_pair?: [string, string] | null; inside?: Inside; past?: Past | null; gdp?: { usd: number; year: number } | null; so_what: string[];
  waiting: Waiting[]; links: { label: string; url: string }[]; changes: string[];
};
export type Size = { mag?: number | null; depth_km?: number | null; alert?: string | null; gdacs?: string | null; severity?: string | null; tsunami?: boolean };
export type EventRow = {
  id: string; kind: Kind; kind_name: string; name: string; country: string | null; lon: number | null; lat: number | null; time: string | null;
  status: "open" | "waiting" | "closed"; opened: string; opened_by: "auto" | "news" | "you" | "backfill" | "older"; last_check: string | null;
  next_check: string | null; seen: string | null; new: number; checks: number; page: string | null; size: Size; folder_mb?: number;
  deaths_likely: Range | null; alert: string | null; news: number; pictures: number;
};
export type BigEvent = EventRow & { place: string | null; sources: Record<string, string>; now?: Snapshot; at?: string; working: boolean; folder: string;
  words?: { kind: string; countries: string[]; day: string; headline: string };
  guessed?: { name: string; found: string; type?: string | null; headline: string } };
export type FromNews = { key: string; kind: Kind; kind_name: string; headline: string; outlet: string | null; date: string; time?: string | null;
  url?: string | null; countries: string[] };
export type Overview = { open: EventRow[]; past: EventRow[]; from_news: FromNews[]; working: Record<string, string>; last_look: string | null;
  notes: string[]; backfilled: string | null; folder: string; on: boolean };
export type CheckRow = { stamp: string; at: string; changes: string[]; news: number; deaths_likely: Range | null; alert: string | null; mag: number | null };
export type Older = { kind: Kind; title: string; day: string; deaths: number | null; size: number | null; lon: number; lat: number; country: string | null; kept: boolean };
export type CompareRow = EventRow & { first_deaths_likely: Range | null; first_picture_after: string | null; strong: number; cost_likely: Range | null;
  aftershocks: number; official: { mag?: number; depth_km?: number; felt?: number; max_mmi?: number; alert?: string } };

export const overview = () => get<Overview>("/bigevents");
export const newCount = () => get<{ open: number; new: number; events: Pick<EventRow, "id" | "name" | "kind" | "kind_name" | "time" | "new" | "alert" | "deaths_likely" | "opened_by" | "country">[] }>("/bigevents/new");
export const eventOne = (id: string, at?: string) => get<BigEvent>(`/bigevents/${encodeURIComponent(id)}`, at ? { at } : {});
export const eventChecks = (id: string) => get<{ checks: CheckRow[] }>(`/bigevents/${encodeURIComponent(id)}/checks`);
export const checkEvent = (id: string) => send<{ started: boolean }>("POST", `/bigevents/${encodeURIComponent(id)}/check`);
export const seenEvent = (id: string) => send<BigEvent>("POST", `/bigevents/${encodeURIComponent(id)}/seen`);
export const setEventStatus = (id: string, status: "open" | "closed") => send<BigEvent>("POST", `/bigevents/${encodeURIComponent(id)}/status`, { status });
export const watchEventZone = (id: string) => send<{ id: string; name: string }>("POST", `/bigevents/${encodeURIComponent(id)}/zone`, {});
export const lookNow = () => send<{ started: boolean }>("POST", "/bigevents/look");
export const openFromNews = (key: string, item?: { headline: string; detail?: string | null; date?: string | null; entities?: string[] }) =>
  send<BigEvent>("POST", "/bigevents/from-news", { key, ...(item ?? {}) });
export const openEvent = (body: { usgs?: string; kind?: Kind; lon?: number; lat?: number; day?: string; title?: string; size?: number | null }) =>
  send<BigEvent>("POST", "/bigevents/open", body);
export const olderEvents = (kind: "EQ" | "VO" | "TS" = "EQ", country?: string, since = 1900, minDeaths = 100) =>
  get<{ rows: Older[] }>("/bigevents/older", { kind, country, since, min_deaths: minDeaths });
export const compareEvents = (ids: string[]) => get<{ rows: CompareRow[] }>("/bigevents/compare", { ids: ids.join(",") });
export const eventPic = (id: string, file: string) => `/api/v1/bigevents/${encodeURIComponent(id)}/pic/${encodeURIComponent(file)}`;
export const eventReport = (id: string) => `/api/v1/bigevents/${encodeURIComponent(id)}/report`;
export const eventHref = (id: string) => `/event?id=${encodeURIComponent(id)}`;

// Whether a headline reads as an event the screen can open (the same words the API uses).
const WORDS = /\b(earthquakes?|quakes?|tremors?|aftershocks?|magnitude[- ]\d|tsunamis?|cyclones?|typhoons?|hurricanes?|tropical storms?|floods?|flooding|landslides?|wildfires?|bushfires?|forest fires?|volcano(es)?|volcanic|eruptions?|erupts?|erupted)\b/i;
export const looksLikeEvent = (headline: string) => WORDS.test(headline) && !/\b(stock|market|price|poll|election)s?\b/i.test(headline);

export function sizeText(r: Pick<EventRow, "kind" | "size" | "alert">): string {
  const s = r.size ?? {};
  const parts: string[] = [];
  if (s.mag != null) parts.push(`M${Number(s.mag).toFixed(1)}`);
  if (s.depth_km != null && r.kind === "EQ") parts.push(`${Math.round(s.depth_km)} km deep`);
  if (s.severity) parts.push(s.severity);
  return parts.join(" · ");
}

export function rangeText(r: Range | null | undefined, unit = ""): string {
  if (!r) return "";
  const f = (v: number) => (v >= 1e6 ? `${v / 1e6}m` : v >= 1e3 ? `${(v / 1e3).toLocaleString()}k` : v.toLocaleString());
  return `${f(r.min)} to ${f(r.max)}${unit}`;
}

// Time in the reader's zone: "Tue 16 Dec 03:12" and how long ago.
export function whenText(iso: string | null | undefined): { local: string; ago: string } {
  if (!iso) return { local: "", ago: "" };
  const d = new Date(iso);
  if (Number.isNaN(+d)) return { local: iso, ago: "" };
  const local = d.toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", year: d.getFullYear() === new Date().getFullYear() ? undefined : "numeric", hour: "2-digit", minute: "2-digit" });
  const mins = Math.round((Date.now() - +d) / 60000);
  const ago = mins < 0 ? "" : mins < 60 ? `${mins} min ago` : mins < 48 * 60 ? `${Math.round(mins / 60)} h ago` : `${Math.round(mins / 1440)} days ago`;
  return { local, ago };
}
