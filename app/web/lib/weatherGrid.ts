// The main map's Weather by month layer: rain, temperature, snow, sunshine, soil moisture, wind, humidity or the drought index
// for every half-degree square in the map's month (the month bar), coloured against that month's 1991-2020
// normal or by its own figure, drawn as tiles by the local API (ERA5 monthly means from Copernicus). A click
// opens the square's card: a round chart of the year picked against the normal. What it shows is kept in
// Settings (weather_grid_measure, weather_grid_show).

import { get } from "@/lib/api";

export const WGRID_LETTER = "Ř";
export type WgMeasure = "rain" | "temp" | "snow" | "sun" | "soil" | "wind" | "humid" | "drought";
export type WgShow = "normal" | "value";
export const WG_MEASURES: WgMeasure[] = ["rain", "temp", "snow", "sun", "soil", "wind", "humid", "drought"];
export const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export type WgKey = { stops: { at: number; colour: string }[]; labels: string[] };
export type WgChoice = { id: WgMeasure; name: string; unit: string; about: string; kind: "amount" | "level" | "index"; loaded: boolean;
  first: number | null; last: string | null; normals: boolean; keys: Record<WgShow, WgKey> };
export type WgChoices = { loaded: boolean; measures: WgChoice[]; vintage?: string | null; source: string; note?: string | null };
export type WgSquare = { measure: WgMeasure; name: string; unit: string; about: string; kind: WgChoice["kind"]; lat: number; lon: number;
  size_deg: number; km: number; km_across: number; from: "grid" | "open-meteo" | null; source?: string;
  years: Record<string, (number | null)[]>; normal: (number | null)[] | null; last?: string | null; note?: string };

let once: Promise<WgChoices> | null = null;
export function wgChoices(): Promise<WgChoices> {
  once ??= get<WgChoices>("/weather-grid/choices").catch((e) => { once = null; throw e; });
  return once;
}

export function wgTiles(measure: WgMeasure, month: string, show: WgShow, vintage?: string | null): string {
  const origin = typeof location !== "undefined" ? location.origin : "";
  const q = new URLSearchParams({ measure, month, show });
  if (vintage) q.set("v", vintage); // new tiles after a refresh, not the browser's kept ones
  return `${origin}/api/v1/weather-grid/tiles/{z}/{x}/{y}.png?${q.toString()}`;
}

export const wgSquare = (lat: number, lon: number, measure: WgMeasure) =>
  get<WgSquare>("/weather-grid/square", { lat: lat.toFixed(3), lon: lon.toFixed(3), measure });

export const wgMeasure = (v: unknown): WgMeasure => (WG_MEASURES.includes(v as WgMeasure) ? (v as WgMeasure) : "rain");
export const wgShow = (v: unknown): WgShow => (v === "value" ? "value" : "normal");

// The key's rows for the map key: the two ends, the middle and two steps between, each with its colour.
export function wgLegend(c: WgChoice | undefined, show: WgShow): { label: string; color: string }[] {
  const k = c?.keys?.[show];
  if (!k) return [];
  const at = (p: number) => {
    const s = k.stops;
    for (let i = 1; i < s.length; i++) if (p <= s[i].at + 1e-9) return s[i].at - p < p - s[i - 1].at ? s[i].colour : s[i - 1].colour;
    return s[s.length - 1].colour;
  };
  return [
    { label: k.labels[0], color: at(0) }, { label: "", color: at(0.25) }, { label: k.labels[1], color: at(0.5) },
    { label: "", color: at(0.75) }, { label: k.labels[2], color: at(1) },
  ];
}

// "62 mm", "14.3 °C", "-1.2"
export function wgValue(v: number | null | undefined, unit: string): string {
  if (v === null || v === undefined) return "–";
  if (unit === "index") return (v > 0 ? "+" : "") + v.toFixed(1);
  if (unit === "°C") return `${v.toFixed(1)} °C`;
  if (unit === "%") return `${v.toFixed(0)}%`;
  if (unit === "km/h") return `${v.toFixed(0)} km/h`;
  return `${Math.round(v).toLocaleString()} ${unit === "hours" ? "h" : unit}`;
}

export const wgTotal = (vals: (number | null)[], kind: string): number | null => {
  const got = vals.filter((v): v is number => v !== null);
  if (got.length < 12) return null;
  const s = got.reduce((a, b) => a + b, 0);
  return kind === "amount" ? s : s / 12;
};

export function placeName(lat: number, lon: number): string {
  return `${Math.abs(lat).toFixed(1)}°${lat < 0 ? "S" : "N"} ${Math.abs(lon).toFixed(1)}°${lon < 0 ? "W" : "E"}`;
}
