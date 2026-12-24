// The shared look: colours that mean something and stay the same everywhere.
// Values live as CSS variables in globals.css (light and dark each have their own),
// so every colour here is read at draw time.

import { cssVar, seriesColor } from "@/lib/colors";
import { compact, formatValue } from "@/lib/format";

// Switches from Settings > Look of charts, kept here so the chart builders (plain functions)
// can read them; lib/settings.ts updates them whenever the settings change.
export const look = { endLabels: true, values: true, findings: true, eventLabels: true };

// A value short enough for a label on a chart: 4.95M, $48.2k, 1.56, 3.4%.
export function shortValue(v: number, unit: string, decimals = 1): string {
  if (unit.startsWith("%")) return `${v.toFixed(decimals)}%`; // "% of GDP", "% gross": the % sign, not the words
  if (Math.abs(v) < 1e4) return formatValue(v, unit, decimals).replace(/ (people|persons)$/, "");
  const c = compact(v);
  return unit === "US dollars" || unit === "US dollars per person" ? `$${c}` : c;
}

// The four countries this app watches most always draw in the same colour, as do the
// world and the main groups; anyone else takes the next free series colour.
export const FIXED_ENTITY: Record<string, string> = {
  NZL: "--c-nzl", AUS: "--c-aus", GBR: "--c-gbr", USA: "--c-usa",
  world: "--c-world", oecd: "--c-oecd", g20: "--c-g20", eu: "--c-eu",
};
// Series colours too close to a fixed one, skipped while that one is on the chart.
const NEAR: Record<string, number[]> = { "--c-usa": [0], "--c-aus": [3], "--c-gbr": [7], "--c-nzl": [], "--c-world": [], "--c-oecd": [6], "--c-g20": [1], "--c-eu": [] };

// A colour per entity id, in order.
export function entityColors(ids: string[]): string[] {
  const fixed = ids.map((id) => FIXED_ENTITY[id] ?? FIXED_ENTITY[id.replace(/:.*$/, "")]);
  const skip = new Set(fixed.filter(Boolean).flatMap((v) => NEAR[v!] ?? []));
  let next = 0;
  return fixed.map((v) => {
    if (v) return cssVar(v);
    while (skip.has(next % 8) && skip.size < 8) next++;
    return seriesColor(next++);
  });
}
export const entityVar = (id: string, i: number) => (FIXED_ENTITY[id] ? `var(${FIXED_ENTITY[id]})` : `var(--series-${(i % 8) + 1})`);

// Continents (and the UN regions named after them) by name.
const CONTINENT: [RegExp, string][] = [
  [/africa/i, "--cont-africa"], [/america|caribbean/i, "--cont-americas"], [/asia/i, "--cont-asia"],
  [/europe/i, "--cont-europe"], [/oceania|australia|pacific|melanesia|polynesia|micronesia/i, "--cont-oceania"], [/antarc/i, "--cont-antarctica"],
];
export function continentVar(name: string | undefined): string {
  const hit = CONTINENT.find(([re]) => re.test(name ?? ""));
  return hit ? hit[1] : "--muted";
}
export const continentColor = (name: string | undefined) => cssVar(continentVar(name));

// A change for the better or worse, given which way is better.
export function changeTone(delta: number, better: string | undefined): "good" | "bad" | "flat" {
  if (!delta || !better || better === "neither") return "flat";
  return (delta > 0) === (better === "higher") ? "good" : "bad";
}

// An SVG path for a small sparkline through [x, y] points, filling w x h.
export function sparkPath(pts: [number, number][], w: number, h: number, pad = 2): string {
  if (pts.length < 2) return "";
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const sx = (x: number) => pad + ((x - x0) / (x1 - x0 || 1)) * (w - 2 * pad);
  const sy = (y: number) => h - pad - ((y - y0) / (y1 - y0 || 1)) * (h - 2 * pad);
  return pts.map((p, i) => `${i ? "L" : "M"}${sx(p[0]).toFixed(1)},${sy(p[1]).toFixed(1)}`).join("");
}

// A category's colour used for words: moved towards the page's ink, so it can be read on a light and on a dark page.
export function textIn(colour: string): string;
export function textIn(colour: string | undefined): string | undefined;
export function textIn(colour: string | undefined) { return colour && `color-mix(in srgb, ${colour} 65%, var(--ink))`; }

// Black or white, whichever reads better on a colour (#rgb, #rrggbb or rgb()).
export function inkOn(colour: string): string {
  const hex = /^#([\da-f]{3}|[\da-f]{6})$/i.exec(colour.trim())?.[1];
  const c = hex ? (hex.length === 3 ? [...hex].map((x) => parseInt(x + x, 16)) : [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16)))
    : (colour.match(/[\d.]+/g) ?? ["255", "255", "255"]).slice(0, 3).map(Number);
  const [r, g, b] = c.map((v) => ((v /= 255) <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.2 ? "#1a1a19" : "#fff";
}
