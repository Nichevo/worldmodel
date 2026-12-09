// Map styles, chosen per map panel (Layers > Look > Style; Settings > Maps sets the one new maps open with):
//   ""       Light, the app's own look (unchanged)
//   "deep"   Deep Water: navy sea in depth bands, graphite land with hill shading, light coasts,
//            glowing amber chokepoints and lanes, italic ocean names
//   "signal" Signal: near-black sea and land, thin bright lines, glowing chokepoints and routes
// Only the map, its key, cards and bars go dark (the panel's CSS class map-style-<id>); the rest of the
// page keeps its theme. A picture under the colours (satellite, night lights...) wins over the style's
// sea and land; the style's lines and labels stay.

import type * as maplibregl from "maplibre-gl";
import type { ExpressionSpecification } from "maplibre-gl";
import { setStyleSea, tileUrl, type Look } from "@/lib/maplook";

export type MapStyle = "" | "deep" | "signal";
export const MAP_STYLES: { id: MapStyle; label: string; gives: string }[] = [
  { id: "", label: "Light", gives: "The app's own look: pale land and sea, the country colours to the fore." },
  { id: "deep", label: "Deep Water", gives: "Navy sea in depth bands, graphite land with hill shading, light coasts and glowing shipping routes: sea lanes, chokepoints, ice and alliances stand out." },
  { id: "signal", label: "Signal", gives: "Near-black, with thin bright lines: routes, borders and alliances glow; the least clutter." },
];
// The style a panel shows: its own (ms: "light", "deep", "signal"), else the Settings default.
export const panelStyle = (ms: string, fallback: string | undefined): MapStyle => (ms === "light" ? "" : styleOk(ms || fallback));
export const styleOk = (s: string | undefined | null): MapStyle => (s === "deep" || s === "signal" ? s : "");

export type StyleTokens = {
  sea: string; land: string; coast: string; coastOpacity: number; ink: string; halo: string; muted: string;
  amber: string; lane: string; route: string; ice: string; iceEdge: string; border: string;
};
export const TOKENS: Record<Exclude<MapStyle, "">, StyleTokens> = {
  deep: { sea: "#132137", land: "#3B4047", coast: "#B4BFCC", coastOpacity: 0.35, ink: "#E6EBF1", halo: "#0B1524", muted: "#8F9AA8",
    amber: "#FFB347", lane: "#E0A040", route: "#7FD3E0", ice: "#EAF4FA", iceEdge: "#FFB347", border: "#C9B79C" },
  signal: { sea: "#06080C", land: "#14181E", coast: "#5E6B7A", coastOpacity: 0.6, ink: "#DDE3EA", halo: "#000000", muted: "#7A8490",
    amber: "#FFB347", lane: "#3FD0C9", route: "#7FB8FF", ice: "#DCEBF5", iceEdge: "#FF6B9A", border: "#9AA5B2" },
};
export const tokensOf = (s: MapStyle): StyleTokens | null => (s ? TOKENS[s] : null);

// Sea depth bands for Deep Water (from ETOPO-like heights in the relief tiles); land left clear.
const DEPTH_BANDS: ExpressionSpecification = ["interpolate", ["linear"], ["elevation"],
  -8000, "#050B15", -6000, "#0A1626", -4000, "#0F1D31", -2500, "#16263D", -1000, "#1C3049", -200, "#26405A", -1, "#2E4C69",
  0, "rgba(0,0,0,0)", 9000, "rgba(0,0,0,0)"];

export const STYLE_PREFIX = "sty-";
// Ocean names drawn in italics on the Deep Water and Signal maps.
const OCEANS: [string, number, number, number][] = [
  ["Pacific Ocean", -165, 8, 1], ["Atlantic Ocean", -35, 20, 1], ["Atlantic Ocean", -20, -25, 1],
  ["Indian Ocean", 78, -20, 1], ["Southern Ocean", 60, -60, 1], ["Southern Ocean", -120, -62, 1], ["Arctic Ocean", 10, 84, 1],
  ["Tasman Sea", 160, -38, 2], ["Coral Sea", 155, -17, 2], ["South China Sea", 114, 13, 2], ["Philippine Sea", 133, 18, 2],
  ["Arabian Sea", 64, 14, 2], ["Bay of Bengal", 88, 14, 2], ["Mediterranean Sea", 18, 35, 2], ["Caribbean Sea", -75, 15, 2],
  ["Gulf of Mexico", -90, 25, 2], ["North Sea", 3, 56, 2], ["Baltic Sea", 19, 58, 2], ["Black Sea", 34, 43.3, 2],
  ["Red Sea", 38.5, 21, 2], ["Persian Gulf", 51.5, 27, 2], ["Sea of Japan", 135, 40, 2], ["Bering Sea", -178, 58, 2],
  ["Barents Sea", 40, 73, 2], ["Kara Sea", 70, 76, 2], ["Norwegian Sea", 2, 68, 2], ["Labrador Sea", -55, 59, 2],
  ["Hudson Bay", -85, 60, 2], ["Gulf of Alaska", -145, 56, 2], ["Weddell Sea", -45, -70, 2], ["Ross Sea", -175, -74, 2],
];
const oceanNames = (): GeoJSON.FeatureCollection => ({ type: "FeatureCollection", features: OCEANS.flatMap(([name, lng, lat, rank]) =>
  [lng, lng + 360, lng - 360].map((x) => ({ type: "Feature" as const, geometry: { type: "Point" as const, coordinates: [x, lat] }, properties: { name, rank } }))) });

// What the layers had before a style changed them, so Light can put it back.
const before = new WeakMap<maplibregl.Map, Map<string, unknown>>();
const current = new WeakMap<maplibregl.Map, MapStyle>();
const hooked = new WeakSet<maplibregl.Map>();

function setPaint(m: maplibregl.Map, layer: string, prop: string, value: unknown) {
  if (!m.getLayer(layer)) return;
  const kept = before.get(m) ?? new Map<string, unknown>();
  before.set(m, kept);
  const key = `${layer}|${prop}`;
  const now = m.getPaintProperty(layer, prop as never);
  if (JSON.stringify(now) === JSON.stringify(value)) return; // unchanged: no new style event (which would restyle again)
  if (!kept.has(key)) kept.set(key, now);
  try { m.setPaintProperty(layer, prop as never, value as never); } catch { /* a value this layer cannot take */ }
}

function restore(m: maplibregl.Map) {
  const kept = before.get(m);
  if (!kept) return;
  for (const [key, v] of kept) {
    const [layer, prop] = key.split("|");
    if (key === "line|line-color") continue; // the globe sets it (WorldMap puts it back)
    if (m.getLayer(layer)) try { m.setPaintProperty(layer, prop as never, v as never); } catch { /* gone */ }
  }
  before.delete(m);
}

// Lines and dots of the layers that read best in a dark style, and every label: restyled as they appear.
function restyleLayers(m: maplibregl.Map, t: StyleTokens, style: MapStyle) {
  const glow = style === "signal" ? 3 : 2;
  setPaint(m, "line", "line-color", t.coast);
  setPaint(m, "line", "line-opacity", t.coastOpacity + 0.25);
  setPaint(m, "hover", "line-color", t.ink);
  setPaint(m, "selected", "line-color", t.amber);
  setPaint(m, "ov-shipping_lanes", "line-color", t.lane);
  setPaint(m, "ov-shipping_lanes", "line-opacity", 0.85);
  setPaint(m, "ov-shipping_lanes", "line-dasharray", [2, 1.5]);
  setPaint(m, "ov-chokepoints", "circle-color", t.amber);
  setPaint(m, "ov-chokepoints", "circle-stroke-color", "#FFE2B0");
  setPaint(m, "ov-chokepoints", "circle-blur", 0.15);
  setPaint(m, "ov-arctic_routes", "line-color", t.route);
  setPaint(m, "ov-sea_ice", "fill-color", t.ice);
  setPaint(m, "ov-sea_ice-shape", "line-color", t.iceEdge);
  setPaint(m, "ov-borders_then", "line-color", t.border);
  setPaint(m, "ov-cables", "line-opacity", 0.9);
  for (const l of m.getStyle()?.layers ?? []) {
    if (l.type !== "symbol" || l.id.startsWith(STYLE_PREFIX)) continue;
    setPaint(m, l.id, "text-color", t.ink);
    setPaint(m, l.id, "text-halo-color", t.halo);
  }
  // A soft glow under the chokepoints and lanes.
  const glowUnder = (src: string, id: string, kind: "circle" | "line") => {
    if (!m.getLayer(src) || m.getLayer(id)) return;
    if (kind === "circle") {
      m.addLayer({ id, type: "circle", source: src, paint: { "circle-color": t.amber, "circle-opacity": 0.28, "circle-blur": 1,
        "circle-radius": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "daily"], 10]], 0, 10, 5, 16, 12, 26] } }, src);
    } else {
      m.addLayer({ id, type: "line", source: src, paint: { "line-color": src === "ov-arctic_routes" ? t.route : t.lane,
        "line-opacity": 0.25, "line-blur": glow * 2, "line-width": glow * 3 } }, src);
    }
  };
  glowUnder("ov-chokepoints", `${STYLE_PREFIX}glow-choke`, "circle");
  glowUnder("ov-shipping_lanes", `${STYLE_PREFIX}glow-lanes`, "line");
  glowUnder("ov-arctic_routes", `${STYLE_PREFIX}glow-arctic`, "line");
  for (const [src, id] of [["ov-chokepoints", "glow-choke"], ["ov-shipping_lanes", "glow-lanes"], ["ov-arctic_routes", "glow-arctic"]]) {
    if (!m.getLayer(src) && m.getLayer(`${STYLE_PREFIX}${id}`)) m.removeLayer(`${STYLE_PREFIX}${id}`);
  }
}

function dropStyleLayers(m: maplibregl.Map) {
  for (const l of m.getStyle()?.layers ?? []) if (l.id.startsWith(STYLE_PREFIX)) m.removeLayer(l.id);
  for (const s of Object.keys(m.getStyle()?.sources ?? {})) if (s.startsWith(STYLE_PREFIX)) m.removeSource(s);
}

// Put a style on a map (or take it off with ""). picture: a picture is under the colours (it keeps its own sea and land).
// "fill" and "line" must be on the map.
export function applyMapStyle(m: maplibregl.Map, style: MapStyle, look: Pick<Look, "map_tiles" | "night_year" | "land_cover_year">, picture: boolean) {
  if (!m.getLayer("fill")) return;
  dropStyleLayers(m);
  restore(m);
  current.set(m, style);
  m.getContainer().classList.toggle("map-style-deep", style === "deep");
  m.getContainer().classList.toggle("map-style-signal", style === "signal");
  const t = tokensOf(style);
  setStyleSea(m, t && !picture ? t.sea : null);
  if (!t) return;
  if (!picture) {
    if (style === "deep") {
      m.addSource(`${STYLE_PREFIX}dem`, { type: "raster-dem", tiles: [tileUrl("relief", look)], tileSize: 256, maxzoom: 12, encoding: "terrarium" });
      m.addLayer({ id: `${STYLE_PREFIX}depth`, type: "color-relief", source: `${STYLE_PREFIX}dem`, paint: { "color-relief-color": DEPTH_BANDS } }, "fill");
      // Hills over the land colours, faint, so graphite land (and country colours) get some shape.
      m.addLayer({ id: `${STYLE_PREFIX}shade`, type: "hillshade", source: `${STYLE_PREFIX}dem`, paint: { "hillshade-exaggeration": 0.35,
        "hillshade-shadow-color": "#000000", "hillshade-highlight-color": "#9AA3AD", "hillshade-accent-color": "#1A1D22", "hillshade-illumination-direction": 315 } }, "line");
    }
    m.addSource(`${STYLE_PREFIX}oceans`, { type: "geojson", data: oceanNames() });
    m.addLayer({ id: `${STYLE_PREFIX}oceans`, type: "symbol", source: `${STYLE_PREFIX}oceans`,
      filter: ["any", ["==", ["get", "rank"], 1], [">=", ["zoom"], 2.6]],
      layout: { "text-field": ["get", "name"], "text-font": ["Noto Sans Italic"], "text-size": ["match", ["get", "rank"], 1, 14, 11],
        "text-letter-spacing": 0.2, "text-max-width": 8, "text-allow-overlap": false, "text-optional": true },
      paint: { "text-color": t.muted, "text-opacity": 0.85 } }, "fill");
  }
  restyleLayers(m, t, style);
  // Layers added later (turned on after the style) take it too.
  if (!hooked.has(m)) {
    hooked.add(m);
    let pending = false;
    m.on("styledata", () => {
      const st = current.get(m);
      const tk = st ? tokensOf(st) : null;
      if (!tk || pending) return;
      pending = true;
      requestAnimationFrame(() => { pending = false; const s2 = current.get(m); if (s2) restyleLayers(m, TOKENS[s2 as "deep"], s2); });
    });
  }
}

// The colour of countries with no figure (and of all land on a plain map) in a style.
export const styleLand = (style: MapStyle, fallback: string) => tokensOf(style)?.land ?? fallback;
