// The main map's "Cities you can open in 3D" layer: each city's built-up edge in your colour, filled where the
// city view also has suburb figures; a dot stands for it while the edge is too small to see. A click opens the
// city's Inside the city page (3D buildings, suburbs, busy hours), which has a button back to the map.
import type * as maplibregl from "maplibre-gl";
import type { ExpressionSpecification } from "maplibre-gl";
import { LABEL_FONT } from "@/lib/mapfont";
import { cssVar } from "@/lib/colors";
import { readSettings } from "@/lib/settings";
import type { Settings } from "@/lib/api";

export const CITY3D = "cities_3d";
export const CITY3D_LETTER = "Č";
const LID = `ov-${CITY3D}`;
export const CITY3D_COLOURS: Record<Settings["map_city3d_colour"], { label: string; hex: string }> = {
  orange: { label: "Orange", hex: "#e8590c" }, blue: { label: "Blue", hex: "#1971c2" }, green: { label: "Green", hex: "#2b8a3e" },
  pink: { label: "Pink", hex: "#d6336c" }, purple: { label: "Purple", hex: "#7048e8" },
};
export const CITY3D_LEAST: [number, string][] = [[50_000, "50,000"], [100_000, "100,000"], [300_000, "300,000"], [1_000_000, "1 million"], [5_000_000, "5 million"]];
export const city3dColour = () => (CITY3D_COLOURS[readSettings().map_city3d_colour] ?? CITY3D_COLOURS.orange).hex;
export const city3dLeast = () => readSettings().map_city3d_least ?? 100_000;

const FIGURES = ["==", ["get", "suburbs"], true];
export const city3dFill = () => ({
  "fill-color": city3dColour(),
  // Paler close in, so the streets under it can be read.
  "fill-opacity": ["interpolate", ["linear"], ["zoom"], 8, ["case", FIGURES, 0.38, 0.14], 12, ["case", FIGURES, 0.14, 0.05]] as unknown as ExpressionSpecification,
});
const width = (id: string | null) => {
  const w = (n: number) => ["case", ["==", ["get", "id"], id ?? ""], n + 2, n];
  return ["interpolate", ["linear"], ["zoom"], 4, w(1), 10, w(2.4)] as unknown as ExpressionSpecification;
};
// Far-out dots, bigger for more people (100,000 to 20 million).
const radius = (id: string | null) => {
  const r = (small: number, big: number) => ["+", ["case", ["==", ["get", "id"], id ?? ""], 2, 0],
    ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "people"], 0]], 300, small, 4500, big]];
  return ["interpolate", ["linear"], ["zoom"], 1, r(1.6, 4.5), 4, r(3, 9), 7, r(4.5, 11)] as unknown as ExpressionSpecification;
};

/** The edge lines, far-out dots and names that go with the filled areas (the map removes them with the layer). */
export function addCity3d(m: maplibregl.Map) {
  const c = city3dColour();
  const names = readSettings().map_city3d_names !== false;
  m.addLayer({ id: `${LID}-shape`, type: "line", source: LID, filter: ["!=", ["geometry-type"], "Point"],
    layout: { "line-join": "round" }, paint: { "line-color": c, "line-width": width(null), "line-opacity": 0.95 } }, "hover");
  m.addLayer({ id: `${LID}-icon`, type: "circle", source: LID, maxzoom: 7.5, filter: ["==", ["geometry-type"], "Point"],
    paint: { "circle-color": c, "circle-radius": radius(null), "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 1.5,
      "circle-opacity": ["interpolate", ["linear"], ["zoom"], 6, 1, 7.5, 0], "circle-stroke-opacity": ["interpolate", ["linear"], ["zoom"], 6, 1, 7.5, 0] } });
  // Dots and names go over the map detail's own labels, which step aside for them.
  m.addLayer({ id: `${LID}-badge`, type: "symbol", source: LID, minzoom: 3.5, maxzoom: 12, filter: ["==", ["geometry-type"], "Point"],
    layout: { visibility: names ? "visible" : "none", "text-field": ["get", "name"], "text-font": LABEL_FONT,
      "text-size": ["interpolate", ["linear"], ["zoom"], 4, 10.5, 9, 13], "text-offset": [0, 0.7], "text-anchor": "top", "text-optional": true,
      "text-padding": 4, "symbol-sort-key": ["-", 0, ["get", "people"]] },
    paint: { "text-color": c, "text-halo-color": cssVar("--surface"), "text-halo-width": 1.6 } });
}

/** The dots and names back on top: the map detail's own labels are added over everything when they load. */
export function raiseCity3d(m: maplibregl.Map) {
  for (const id of [`${LID}-icon`, `${LID}-badge`]) if (m.getLayer(id)) m.moveLayer(id);
}

/** A new colour, or names switched, without asking for the cities again. */
export function restyleCity3d(m: maplibregl.Map) {
  if (!m.getLayer(LID)) return;
  const c = city3dColour();
  m.setPaintProperty(LID, "fill-color", c);
  if (m.getLayer(`${LID}-shape`)) m.setPaintProperty(`${LID}-shape`, "line-color", c);
  if (m.getLayer(`${LID}-icon`)) m.setPaintProperty(`${LID}-icon`, "circle-color", c);
  if (m.getLayer(`${LID}-badge`)) {
    m.setPaintProperty(`${LID}-badge`, "text-color", c);
    m.setLayoutProperty(`${LID}-badge`, "visibility", readSettings().map_city3d_names !== false ? "visible" : "none");
  }
}

export type City3d = { id: string; name: string; people: number; suburbs: boolean; lat: number; lon: number };

/** The city whose edge (or far-out dot) is under a point of the map, if the layer is on. */
export function city3dAt(m: maplibregl.Map, pt: maplibregl.Point): City3d | null {
  if (!m.getLayer(LID)) return null;
  const dots = m.getLayer(`${LID}-icon`) && m.getZoom() < 7
    ? m.queryRenderedFeatures([[pt.x - 5, pt.y - 5], [pt.x + 5, pt.y + 5]], { layers: [`${LID}-icon`] })[0] : undefined;
  const f = dots ?? m.queryRenderedFeatures(pt, { layers: [LID] })[0];
  return f ? (f.properties as unknown as City3d) : null;
}

const marked = new WeakMap<maplibregl.Map, string | null>();
/** Thickens the edge of the city pointed at. */
export function markCity3d(m: maplibregl.Map, id: string | null) {
  if ((marked.get(m) ?? null) === id) return;
  marked.set(m, id);
  if (m.getLayer(`${LID}-shape`)) m.setPaintProperty(`${LID}-shape`, "line-width", width(id));
  if (m.getLayer(`${LID}-icon`)) m.setPaintProperty(`${LID}-icon`, "circle-radius", radius(id));
}

const BACK = "wm.insideBack";
/** Called on the way into a city: where its "Back to the map" button goes. */
export function rememberBack() {
  try { window.sessionStorage.setItem(BACK, window.location.pathname + window.location.search); } catch { /* blocked: the main map */ }
}
/** The map page the city was opened from, or the main map (which opens as it was left). */
export function backToMap(): string {
  try {
    const b = window.sessionStorage.getItem(BACK);
    return b && b.startsWith("/") && !b.startsWith("//") ? b : "/";
  } catch { return "/"; }
}

/** The address of a city's 3D view, opened from the map: over the city, or where you clicked if already close in. */
export function city3dHref(m: maplibregl.Map, c: City3d, at: { lng: number; lat: number }): string {
  const close = m.getZoom() >= 10;
  const [lon, lat] = close ? [at.lng, at.lat] : [Number(c.lon), Number(c.lat)];
  const v = [lon.toFixed(5), lat.toFixed(5), Math.max(m.getZoom(), 11.1).toFixed(2), m.getBearing().toFixed(0), m.getPitch().toFixed(0)].join(",");
  return `/city/${encodeURIComponent(c.id)}/inside?from=${v}`;
}
