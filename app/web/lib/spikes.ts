// Spikes: map layers whose points carry a number drawn as upright spikes instead of dots, the
// spike's height standing for the number (fighting deaths, an earthquake's energy, a city's
// people...), and the map's country figure as one spike per country. Spikes stand straight up on
// the screen, so they read the same on the flat map and the globe without tilting, and those
// nearer the bottom of the screen are drawn over those behind, which gives a mountain-range look
// where points crowd together.
//
// Each spike is a small picture made on demand (the map's missing-image resolver) for its width, height and
// colour, so a symbol layer can draw thousands of them; heights are rounded to 2 px steps so the
// pictures are shared. The layer's dots stay on the map, see-through, so hover and click work at
// the spike's foot as before.

import type { ExpressionSpecification, LayerSpecification, Map as MlMap, SymbolLayerSpecification } from "maplibre-gl";
import type { Settings } from "@/lib/api";
import { LABEL_FONT } from "@/lib/basemap";
import { cssVar } from "@/lib/colors";
import { resolveImages } from "@/lib/mapIcons";

type Props = Record<string, unknown>;
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : typeof v === "string" && v.trim() !== "" && Number.isFinite(+v) ? +v : null);
const big = (v: number) => (Math.abs(v) >= 1e9 ? `${(v / 1e9).toFixed(1)} billion` : Math.abs(v) >= 1e6 ? `${(v / 1e6).toFixed(1)} million` : Math.round(v).toLocaleString());
const named = (p: Props, s: string) => (p.name ? `${p.name}: ${s}` : s);

export type SpikeDef = {
  value: (p: Props) => number | null; // the spike's height stands for this (negative: a spike pointing down)
  label: (v: number, p: Props, n: number) => string; // the tallest spike's label (n: points joined into it)
  what: string; // what the height shows, for the key and the Layers panel
  join?: (p: Props) => string; // points close together add up into one spike, kept apart by this (their colour)
  colour?: "circle-color" | "circle-stroke-color" | "fill-color"; // the paint the spike takes its colour from (default circle-color)
};

// The layers that can be drawn as spikes, by layer id.
export const SPIKES: Record<string, SpikeDef> = {
  conflict_events: { value: (p) => num(p.deaths), what: "deaths", join: (p) => String(p.kind ?? ""),
    label: (v) => `${Math.round(v).toLocaleString()} deaths` },
  // Height by energy released: each step of magnitude is about 32 times the energy.
  earthquakes: { value: (p) => { const m = num(p.mag); return m === null ? null : 10 ** (1.5 * (m - 5)); }, what: "energy released (magnitude)",
    label: (_v, p) => named(p, `magnitude ${num(p.mag)?.toFixed(1)}`) },
  fires_now: { value: (p) => num(p.frp), what: "fire power (MW)", join: () => "", label: (v, _p, n) => `${big(v)} MW fire power${n > 1 ? ` (${n} fires)` : ""}` },
  fires_week: { value: (p) => num(p.frp), what: "fire power (MW)", join: () => "", label: (v, _p, n) => `${big(v)} MW fire power${n > 1 ? ` (${n} fires)` : ""}` },
  major_cities: { value: (p) => num(p.population), what: "people", label: (v, p) => named(p, `${big(v)} people`) },
  towns: { value: (p) => num(p.population), what: "people", label: (v, p) => named(p, `${big(v)} people`) },
  urban_centres: { value: (p) => num(p.people), what: "people in the city area", colour: "fill-color", label: (v, p) => named(p, `${big(v)} people`) },
  pop_grid: { value: (p) => num(p.people), what: "people in each square", label: (v, p) => `${big(v)} people in a ${p.deg}° square` },
  city_stress: { value: (p) => num(p.score), what: "stress score (0 to 10)", label: (v, p) => named(p, `${v.toFixed(1)} of 10`) },
  heat_now: { value: (p) => { const t = num(p.peak); return t === null ? null : Math.max(0.5, t - 30); }, what: "hottest day, °C over 30", colour: "circle-stroke-color",
    label: (_v, p) => named(p, `${num(p.peak)?.toFixed(0)} °C`) },
  air_now: { value: (p) => num(p.us_aqi), what: "air quality index (US AQI)", label: (v, p) => named(p, `AQI ${Math.round(v)}`) },
  power_plants: { value: (p) => num(p.mw), what: "capacity (MW)", label: (v, p) => named(p, `${big(v)} MW`) },
  ports: { value: (p) => num(p.calls), what: "ship calls a year", label: (v, p) => named(p, `${big(v)} ship calls a year`) },
  port_pressure: { value: (p) => num(p.vs_normal), what: "ships against normal (%; down: fewer)",
    label: (v, p) => named(p, `${v > 0 ? "+" : ""}${Math.round(v)}% against normal`) },
  airport_busy: { value: (p) => num(p.per_day), what: "flights a day", label: (v, p) => named(p, `${big(v)} flights a day`) },
};
export const COUNTRY_SPIKE = "country"; // the map's own country figure, one spike at each country's middle
// In a panel's spike letters (Panel.sp), the cartogram's letter stands for the country figure: it can't be spiked itself.
export const COUNTRY_SPIKE_LETTER = "/";

export type SpikeLook = Pick<Settings, "map_spike_height" | "map_spike_width" | "map_spike_join" | "map_spike_scale" | "map_spike_label">;

export type SpikeTop = { lng: number; lat: number; h: number; down: boolean; label: string } | null;

// Where a feature's spike stands: a point itself; an area (city outlines) at the lat and lon it carries, else
// the middle of its outline's box.
function pointOf(f: GeoJSON.Feature): [number, number] | null {
  const g = f.geometry;
  if (!g) return null;
  if (g.type === "Point") return [g.coordinates[0], g.coordinates[1]];
  const p = (f.properties ?? {}) as Props;
  const lat = num(p.lat), lon = num(p.lon);
  if (lat !== null && lon !== null) return [lon, lat];
  if (g.type !== "Polygon" && g.type !== "MultiPolygon") return null;
  const ring = g.type === "Polygon" ? g.coordinates[0] : g.coordinates[0]?.[0];
  if (!ring?.length) return null;
  let w = Infinity, e = -Infinity, s = Infinity, n = -Infinity;
  for (const [x, y] of ring) { w = Math.min(w, x); e = Math.max(e, x); s = Math.min(s, y); n = Math.max(n, y); }
  return [(w + e) / 2, (s + n) / 2];
}

// The spike features for a layer's points: value, height in px (2 px steps) and way up, with nearby
// points added up where the layer allows it. Returns the tallest too, for its label.
export function spikeFeatures(id: string, fc: GeoJSON.FeatureCollection, look: SpikeLook, def: SpikeDef | undefined = SPIKES[id]):
  { fc: GeoJSON.FeatureCollection; top: SpikeTop; max: number } {
  if (!def) return { fc: { type: "FeatureCollection", features: [] }, top: null, max: 0 };
  type Pt = { lng: number; lat: number; v: number; p: Props; n: number };
  let pts: Pt[] = [];
  for (const f of fc.features) {
    const at = pointOf(f);
    if (!at) continue;
    const v = def.value((f.properties ?? {}) as Props);
    if (v === null || v === 0) continue;
    pts.push({ lng: at[0], lat: at[1], v, p: (f.properties ?? {}) as Props, n: 1 });
  }
  const step = def.join ? +look.map_spike_join : 0;
  if (step > 0) {
    // Into cells of step degrees, kept apart by colour; the spike stands at the cell's weighted middle
    // and keeps the biggest point's details.
    const cells = new Map<string, { sx: number; sy: number; w: number; v: number; n: number; best: Pt }>();
    for (const pt of pts) {
      const k = `${Math.floor(pt.lng / step)}:${Math.floor(pt.lat / step)}:${def.join!(pt.p)}:${pt.v < 0 ? "-" : "+"}`;
      const w = Math.abs(pt.v) + 0.01;
      const c = cells.get(k);
      if (!c) cells.set(k, { sx: pt.lng * w, sy: pt.lat * w, w, v: pt.v, n: 1, best: pt });
      else { c.sx += pt.lng * w; c.sy += pt.lat * w; c.w += w; c.v += pt.v; c.n += 1; if (Math.abs(pt.v) > Math.abs(c.best.v)) c.best = pt; }
    }
    pts = [...cells.values()].map((c) => ({ lng: c.sx / c.w, lat: c.sy / c.w, v: c.v, p: c.best.p, n: c.n }));
  }
  const max = pts.reduce((a, b) => Math.max(a, Math.abs(b.v)), 0);
  if (!max) return { fc: { type: "FeatureCollection", features: [] }, top: null, max: 0 };
  const H = look.map_spike_height;
  const height = (v: number) => {
    const f = Math.abs(v) / max;
    return Math.max(2, Math.round(((look.map_spike_scale === "sqrt" ? Math.sqrt(f) : f) * H) / 2) * 2);
  };
  let best: Pt | null = null;
  const features: GeoJSON.Feature[] = pts.map((pt) => {
    if (!best || Math.abs(pt.v) > Math.abs(best.v)) best = pt;
    return { type: "Feature", geometry: { type: "Point", coordinates: [pt.lng, pt.lat] },
      properties: { ...pt.p, _v: pt.v, _n: pt.n, _h: height(pt.v), _d: pt.v < 0 ? 1 : 0 } };
  });
  const b = best as Pt | null;
  const top = b && look.map_spike_label ? { lng: b.lng, lat: b.lat, h: height(b.v), down: b.v < 0, label: def.label(Math.abs(b.v), b.p, b.n) } : null;
  return { fc: { type: "FeatureCollection", features }, top, max };
}

// The spike pictures: "spike:<width>:<height>:<0 up|1 down>:<colour>", made when the map first asks.
const PR = 2;
export function watchSpikeImages(m: MlMap) {
  const flagged = m as MlMap & { _spikes?: boolean };
  if (flagged._spikes) return;
  flagged._spikes = true;
  resolveImages(m, "spike:", (id: string) => {
    if (m.hasImage(id)) return;
    const [, ws, hs, ds, ...rest] = id.split(":");
    const colour = rest.join(":") || "#c92a2a";
    const w = Math.max(2, +ws || 7), h = Math.max(2, +hs || 2), down = ds === "1";
    const W = Math.ceil(w * PR) + 2, Hh = Math.ceil(h * PR) + 1;
    const c = document.createElement("canvas");
    c.width = W; c.height = Hh;
    const x = c.getContext("2d");
    if (!x) return;
    if (down) { x.translate(0, Hh); x.scale(1, -1); }
    const foot = Hh - 0.5, mid = W / 2;
    x.beginPath(); x.moveTo(1, foot); x.lineTo(mid, 0.5); x.lineTo(W - 1, foot); x.closePath();
    x.globalAlpha = 0.85; x.fillStyle = colour; x.fill();
    // A darker left edge and a light right one, so crowded spikes stay apart.
    x.globalAlpha = 1; x.lineWidth = 1;
    x.beginPath(); x.moveTo(1, foot); x.lineTo(mid, 0.5); x.strokeStyle = "rgba(0,0,0,0.45)"; x.stroke();
    x.beginPath(); x.moveTo(mid, 0.5); x.lineTo(W - 1, foot); x.strokeStyle = "rgba(255,255,255,0.35)"; x.stroke();
    try { m.addImage(id, x.getImageData(0, 0, W, Hh), { pixelRatio: PR }); } catch { /* added meanwhile */ }
  });
}

// The colour a spike takes: the layer's own paint (as a string, for the picture's name).
export function spikeColour(paint: Record<string, unknown> | undefined, def: SpikeDef | undefined): ExpressionSpecification {
  const c = paint?.[def?.colour ?? "circle-color"] ?? "#c92a2a";
  return ["to-string", c] as unknown as ExpressionSpecification;
}

// The symbol layer drawing a source of spike features.
export function spikeLayer(lid: string, source: string, colour: ExpressionSpecification | string, width: number): LayerSpecification {
  const layout: SymbolLayerSpecification["layout"] = {
    "icon-image": ["concat", "spike:", String(width), ":", ["to-string", ["get", "_h"]], ":", ["to-string", ["get", "_d"]], ":",
      typeof colour === "string" ? colour : colour] as unknown as ExpressionSpecification,
    "icon-anchor": ["case", ["==", ["get", "_d"], 1], "top", "bottom"] as unknown as ExpressionSpecification,
    "icon-allow-overlap": true, "icon-ignore-placement": true,
    "icon-pitch-alignment": "viewport", "icon-rotation-alignment": "viewport",
    "symbol-z-order": "viewport-y",
  };
  return { id: lid, type: "symbol", source, layout, paint: { "icon-opacity": 0.95 } };
}

// The tallest spike's label, written just over its tip.
export function spikeTopLayer(lid: string, source: string): LayerSpecification {
  return { id: lid, type: "symbol", source,
    layout: { "text-field": ["get", "label"], "text-font": LABEL_FONT, "text-size": 12.5, "text-anchor": "bottom",
      "text-allow-overlap": true, "text-ignore-placement": true, "text-pitch-alignment": "viewport", "text-max-width": 30 },
    paint: { "text-color": cssVar("--ink") || "#222", "text-halo-color": cssVar("--surface") || "#fff", "text-halo-width": 1.6 } };
}
export const topFeatures = (top: SpikeTop): GeoJSON.FeatureCollection => ({ type: "FeatureCollection", features: top
  ? [{ type: "Feature", geometry: { type: "Point", coordinates: [top.lng, top.lat] }, properties: { label: top.label } }] : [] });
// How far the label sits above (or below) the point: just past the tip.
export const topTranslate = (top: SpikeTop): [number, number] => (top ? [0, top.down ? top.h + 18 : -(top.h + 3)] : [0, 0]);

// Parse a panel's spike letters (Panel.sp): the letters of map layers drawn as spikes, and the country figure.
export function spikeLettersOk(s: string, letters: (c: string) => boolean): string {
  return [...new Set(s)].filter((c) => c === COUNTRY_SPIKE_LETTER || letters(c)).join("");
}
