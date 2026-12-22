// The map's month: what the layers that follow a month show (alliances and blocs, borders of the time,
// sea ice, weather by month). Kept in Settings (map_month, "" = the latest month), shared by every map panel, and moved by
// the month bar under the map. In history mode (Then) it follows the Then year.

import { useSyncExternalStore } from "react";
import { saveSettings, useSettings } from "@/lib/settings";
import { MAP_LAYERS } from "@/lib/workspace";

// The layers that follow the month, by id; the month bar shows while one of them is on.
export const MONTH_LAYER_IDS = ["alliances", "borders_then", "ohm_borders", "sea_ice", "weather_month"] as const;
// (worked out when asked: lib/layers reads this file, and lib/workspace reads lib/layers through lib/spikes)
export const monthLetters = () => MAP_LAYERS.filter((m) => (MONTH_LAYER_IDS as readonly string[]).includes(m.id)).map((m) => m.letter).join("");
export const hasMonthLayer = (letters: string) => [...monthLetters()].some((l) => letters.includes(l));

export const FIRST_MONTH = "1886-01"; // CShapes starts in 1886
export const MONTH_RE = /^\d{4}-(0[1-9]|1[0-2])$/;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// Last month: the newest whole month (this month's outlines are not out yet).
export function latestMonth(today = new Date()): string {
  const d = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth() - 1, 1));
  return d.toISOString().slice(0, 7);
}
export const monthIndex = (m: string) => +m.slice(0, 4) * 12 + (+m.slice(5, 7) - 1);
export const monthOf = (i: number) => `${Math.floor(i / 12)}-${String((i % 12) + 1).padStart(2, "0")}`;
export const monthLabel = (m: string) => (MONTH_RE.test(m) ? `${MONTHS[+m.slice(5, 7) - 1]} ${m.slice(0, 4)}` : m);
export const clampMonth = (m: string) => {
  const last = latestMonth();
  if (!MONTH_RE.test(m)) return last;
  return m < FIRST_MONTH ? FIRST_MONTH : m > last ? last : m;
};

let month: string | null = null; // null: as Settings has it
const subs = new Set<() => void>();
let saveTimer: ReturnType<typeof setTimeout> | undefined;

// Move the map's month ("" = always the latest). Layers that follow it are told at once; Settings a moment later.
export function setMapMonth(m: string) {
  month = m === "" ? "" : clampMonth(m);
  subs.forEach((f) => f());
  if (typeof window !== "undefined") window.dispatchEvent(new Event("wm-map-month"));
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => saveSettings({ map_month: month ?? "" }).catch(() => {}), 1000);
}

let kept = ""; // the Settings value, for mapMonthNow outside React
// The month the layers show now (YYYY-MM).
export function mapMonthNow(): string {
  const m = month ?? kept;
  return m ? clampMonth(m) : latestMonth();
}

// The month the layers show, and whether it is "latest" (follows the calendar).
export function useMapMonth(): { month: string; latest: boolean } {
  const s = useSettings();
  kept = s.map_month ?? "";
  const raw = useSyncExternalStore((f) => { subs.add(f); return () => { subs.delete(f); }; },
    () => month ?? s.map_month ?? "", () => s.map_month ?? "");
  return { month: raw ? clampMonth(raw) : latestMonth(), latest: !raw };
}
