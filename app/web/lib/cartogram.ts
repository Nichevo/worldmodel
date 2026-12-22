// The cartogram as a layer on the main map: one circle (or square) per country, its area in
// proportion to a figure, starting at the country's centre and nudged apart so none overlap
// (Dorling style, the same as Map shapes > Cartogram). The circles are worked out on a flat
// Web Mercator sheet and handed to MapLibre as shapes, so they grow and shrink with the zoom.

import { dorling } from "@/lib/shapes";

export type CartoShape = "c" | "s";
export type CartoColour = "k" | "m" | "o"; // continent, the map's own colours, one colour
export type CartoUnder = "c" | "f" | "p"; // countries underneath: their colours, faded, plain
// fill: a second figure shown as a level inside each circle, like water in a glass ("" = none).
export type CartoOptions = { indicator: string; shape: CartoShape; colour: CartoColour; under: CartoUnder; fixed: boolean; fill: string };

export const CARTO_LETTER = "/";
export const CARTO_DEFAULT: CartoOptions = { indicator: "pop_total", shape: "c", colour: "k", under: "f", fixed: true, fill: "" };
export const CARTO_RE = /^[a-z0-9_]*(,[cs]?(,[kmo]?(,[cfp]?(,[01]?(,[a-z0-9_]*)?)?)?)?)?$/;

// Panel token form: "gdp_usd,s,m,f,0,median_age", trailing defaults dropped ("" = all defaults).
export function cartoOptions(token: string): CartoOptions {
  const [indicator, shape, colour, under, fixed, fill] = (CARTO_RE.test(token) ? token : "").split(",");
  return {
    indicator: indicator || CARTO_DEFAULT.indicator,
    shape: shape === "s" ? "s" : "c",
    colour: colour === "m" || colour === "o" ? colour : "k",
    under: under === "c" || under === "p" ? under : "f",
    fixed: fixed !== "0",
    fill: fill || "",
  };
}

export function cartoToken(o: CartoOptions): string {
  const parts = [o.indicator === CARTO_DEFAULT.indicator ? "" : o.indicator, o.shape === "c" ? "" : o.shape,
    o.colour === "k" ? "" : o.colour, o.under === "f" ? "" : o.under, o.fixed ? "" : "0", o.fill];
  while (parts.length && parts[parts.length - 1] === "") parts.pop();
  return parts.join(",");
}

// The flat sheet: 1000 px wide, cut in the Atlantic (30°W) so the Pacific stays whole, as the map opens.
export const SHEET = 1000;
const CUT = -30;
const RAD = Math.PI / 180;
const MAX_LAT = 82;
const toX = (lng: number) => ((((lng - CUT) % 360) + 360) % 360) / 360 * SHEET;
const toY = (lat: number) => {
  const p = Math.max(-MAX_LAT, Math.min(MAX_LAT, lat)) * RAD;
  return (0.5 - Math.log(Math.tan(Math.PI / 4 + p / 2)) / (2 * Math.PI)) * SHEET;
};
const toLng = (x: number) => (x / SHEET) * 360 + CUT;
const toLat = (y: number) => (2 * Math.atan(Math.exp((0.5 - y / SHEET) * 2 * Math.PI)) - Math.PI / 2) / RAD;

// radius (sheet px) = k * sqrt(value). All the circles together cover about a tenth of the sheet
// (the lived-in part of the world between about 56°S and 75°N is about 60% of it), and the biggest is
// held to 6% of its width so one giant can't fill the map.
const COVER = 0.1;
const MAX_R = 0.06 * SHEET;
export type CartoScale = { k: number };
export function cartoScale(values: number[]): CartoScale | null {
  const vals = values.filter((v) => v > 0);
  const tot = vals.reduce((s, v) => s + v, 0), big = Math.max(0, ...vals);
  if (tot <= 0 || big <= 0) return null;
  return { k: Math.min(Math.sqrt((COVER * SHEET * SHEET) / (Math.PI * tot)), MAX_R / Math.sqrt(big)) };
}
// One scale for every year: the year needing the smallest circles (usually the biggest total).
export function fixedScale(rows: Record<string, (number | null)[]>, years: number, keep: (id: string) => boolean): CartoScale | null {
  let best: CartoScale | null = null;
  for (let i = 0; i < years; i++) {
    const s = cartoScale(Object.entries(rows).filter(([id]) => keep(id)).map(([, vs]) => vs[i] ?? 0));
    if (s && (!best || s.k < best.k)) best = s;
  }
  return best;
}

// level: how full the circle is (0-1) for the fill figure, null when it has none.
export type CartoItem = { id: string; name: string; value: number; year: number; color: string; label: string; short: string; level?: number | null };
export type CartoShapes = { shapes: GeoJSON.FeatureCollection; labels: GeoJSON.FeatureCollection; fills: GeoJSON.FeatureCollection };

// The fill's scale: from a round number at or under the lowest figure to one at or over the highest,
// over every year, so a level means the same thing in 1950 and 2100.
export function fillBounds(values: number[]): [number, number] | null {
  const vs = values.filter((v) => Number.isFinite(v));
  if (!vs.length) return null;
  let lo = Math.min(...vs), hi = Math.max(...vs);
  if (hi === lo) { hi = lo + 1; }
  const step = 10 ** Math.floor(Math.log10(hi - lo));
  lo = lo >= 0 && lo < (hi - lo) * 0.25 ? 0 : Math.floor(lo / step) * step;
  hi = Math.ceil(hi / step) * step;
  return hi > lo ? [lo, hi] : null;
}
export const fillLevel = (v: number, b: [number, number]) => Math.max(0, Math.min(1, (v - b[0]) / (b[1] - b[0])));

// Circles (or squares of the same area) as shapes on the map, and a point at each one's middle for
// its label; r is the radius in sheet px (the label layer turns it into screen px for the zoom).
export function cartoShapes(items: CartoItem[], centres: Record<string, [number, number]>, scale: CartoScale, shape: CartoShape): CartoShapes {
  const start = items.filter((i) => centres[i.id] && i.value > 0)
    .map((i) => ({ id: i.id, x: toX(centres[i.id][0]), y: toY(centres[i.id][1]), value: i.value }));
  const top = Math.max(1e-12, ...start.map((s) => s.value));
  const bubbles = dorling(start, scale.k * Math.sqrt(top), 400, undefined, top, 0.012);
  const byId = new Map(items.map((i) => [i.id, i]));
  const shapes: GeoJSON.Feature[] = [];
  const labels: GeoJSON.Feature[] = [];
  const fills: GeoJSON.Feature[] = [];
  // Biggest first, so smaller ones are drawn over them.
  for (const b of [...bubbles].sort((a, c) => c.r - a.r)) {
    const it = byId.get(b.id)!;
    let ring: number[][];
    if (shape === "s") {
      const h = (b.r * 1.772) / 2; // a square with the circle's area
      ring = [[-h, -h], [h, -h], [h, h], [-h, h], [-h, -h]].map(([dx, dy]) => [toLng(b.x + dx), toLat(b.y + dy)]);
    } else {
      const n = b.r > 20 ? 64 : 32;
      ring = Array.from({ length: n + 1 }, (_, j) => {
        const a = (j / n) * 2 * Math.PI;
        return [toLng(b.x + b.r * Math.cos(a)), toLat(b.y + b.r * Math.sin(a))];
      });
    }
    const props = { iso3: b.id, name: it.name, color: it.color, r: b.r, label: it.label, short: it.short, value: it.value };
    shapes.push({ type: "Feature", properties: props, geometry: { type: "Polygon", coordinates: [ring] } });
    // The fill: the part of the shape below its level (sheet y runs downwards, so the bottom is +r).
    const level = it.level;
    if (level !== null && level !== undefined && level > 0.005) {
      let part: number[][];
      if (shape === "s") {
        const h = (b.r * 1.772) / 2, top = h - 2 * h * level;
        part = [[-h, top], [h, top], [h, h], [-h, h], [-h, top]].map(([dx, dy]) => [toLng(b.x + dx), toLat(b.y + dy)]);
      } else {
        const a0 = Math.asin(Math.max(-1, Math.min(1, 1 - 2 * level)));
        const n = b.r > 20 ? 48 : 24;
        part = Array.from({ length: n + 1 }, (_, j) => {
          const a = a0 + ((Math.PI - 2 * a0) * j) / n;
          return [toLng(b.x + b.r * Math.cos(a)), toLat(b.y + b.r * Math.sin(a))];
        });
        part.push(part[0]);
      }
      fills.push({ type: "Feature", properties: props, geometry: { type: "Polygon", coordinates: [part] } });
    }
    labels.push({ type: "Feature", properties: props, geometry: { type: "Point", coordinates: [toLng(b.x), toLat(b.y)] } });
  }
  return { shapes: { type: "FeatureCollection", features: shapes }, labels: { type: "FeatureCollection", features: labels },
    fills: { type: "FeatureCollection", features: fills } };
}

// Sheet px to screen px at a zoom (MapLibre draws the world 512 px wide at zoom 0).
export const sheetToScreen = (zoom: number) => (512 * 2 ** zoom) / SHEET;
