// What sits under the country colours (Settings > Maps, and the Layers panel's Background):
//   plain      nothing: the page colour, as before
//   relief     heights and sea depths, coloured and hill-shaded in the browser from AWS Terrain
//              Tiles (classic colours, grey shading only, or shading over the satellite picture)
//   satellite  Sentinel-2 cloudless by EOX
//   sharp      LINZ aerial photos in New Zealand (through the app's server, with your free LINZ key) over
//              Esri World Imagery elsewhere (straight from Esri, for looking only), or over the EOX picture
//   night      night lights (NASA Black Marble 2016 or 2012, or last night's VIIRS picture)
//   landcover  ESA WorldCover 2021 or 2020 at 10 m (trees, crops, built-up, water...), from Terrascope
// Tiles come through the app's server, which serves the copies saved on this PC and fetches
// the rest online ("Saved copies first"), or straight from the sites ("Always online").
// With a picture on, the country colours turn see-through (Settings > Maps > colours over
// pictures) and countries without a figure are left clear so the picture shows.

import type * as maplibregl from "maplibre-gl";
import type { ExpressionSpecification } from "maplibre-gl";
import type { Settings } from "@/lib/api";
import { cssVar } from "@/lib/colors";

export type Look = Pick<Settings, "map_look" | "relief_style" | "relief_shading" | "map_colours_over" | "night_year" | "map_3d" | "map_3d_exaggeration" | "map_tiles">
  & { land_cover_year?: string; sharp_outside_nz?: "esri" | "eox" };

// Sharp pictures: Esri's are read by the browser straight from Esri and never saved or sent to AI (its terms).
export const ESRI_NOW = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}";
export const ESRI_ATTRIBUTION = "Imagery: <a href=\"https://www.arcgis.com/home/item.html?id=10df2279f9684e4a9f6a7f08febac2a9\">Esri World Imagery</a> (Maxar, Earthstar Geographics and others)";
export const LINZ_ATTRIBUTION = "Aerial photos: <a href=\"https://basemaps.linz.govt.nz\">Toitū Te Whenua LINZ</a> (CC BY 4.0)";
export const NZ_BOUNDS: [number, number, number, number] = [165.8, -47.5, 178.9, -34.0];
// LINZ aerial photos through the app's server (it holds the key): the best picture, or one survey by name.
export const aerialTiles = (layer = "aerial") => `${typeof location !== "undefined" ? location.origin : ""}/api/v1/tiles/aerial/{z}/{x}/{y}${layer === "aerial" ? "" : `?t=${layer}`}`;

const ONLINE: Record<string, string> = {
  relief: "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png",
  satellite: "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2020_3857/default/g/{z}/{y}/{x}.jpg",
  night: "https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/{layer}/default/{t}/GoogleMapsCompatible_Level8/{z}/{y}/{x}.png",
  // Terrascope's map proxy ({t} is the year's layer: 2021 v2, 2020 v1); the old services.terrascope.be address stopped answering.
  landcover: "https://mapproxy.terrascope.be/mapproxy/wmts/{t}/webmercator/{z}/{x}/{y}.png",
};
export const ATTRIBUTION: Record<string, string> = {
  relief: "Heights: <a href=\"https://registry.opendata.aws/terrain-tiles/\">AWS Terrain Tiles</a> (SRTM, GMTED, ETOPO1)",
  satellite: "<a href=\"https://s2maps.eu\">Sentinel-2 cloudless 2020</a> by EOX (Copernicus Sentinel data 2020)",
  night: "Night lights: NASA Earth Observatory Black Marble, VIIRS (<a href=\"https://earthdata.nasa.gov/gibs\">NASA GIBS</a>)",
  landcover: "Land cover: <a href=\"https://esa-worldcover.org\">ESA WorldCover</a> (CC BY 4.0), Terrascope",
};
const MAXZOOM: Record<string, number> = { relief: 15, satellite: 15, night: 8, landcover: 14 };
// WorldCover classes and their colours in the pictures (the legend under the map).
export const LAND_COVER: [string, string][] = [["Tree cover", "#006400"], ["Shrubland", "#ffbb22"], ["Grassland", "#ffff4c"],
  ["Cropland", "#f096ff"], ["Built-up", "#fa0000"], ["Bare or sparse", "#b4b4b4"], ["Snow and ice", "#f0f0f0"],
  ["Water", "#0064c8"], ["Wetland", "#0096a0"], ["Mangroves", "#00cf75"], ["Moss and lichen", "#fae6a0"]];
export const LOOK_PREFIX = "look-";

// How far in each picture is worth zooming. The map's own limit is the larger of this and the
// map detail's (maxZoomFor), set in one place (WorldMap), so changing one never cuts the other:
// "Countries only" used to drop a sharp aerial view from 19 to 16 and jump the map out.
// Sharp aerial: LINZ photos go to 21 inside New Zealand; Esri elsewhere stops at 19 and is enlarged.
export const lookMaxZoom = (look: Pick<Look, "map_look">) =>
  look.map_look === "night" ? 8 : look.map_look === "sharp" ? 21 : 12;

const yesterday = () => new Date(Date.now() - 86_400_000).toISOString().slice(0, 10);

export function tileUrl(set: "relief" | "satellite" | "night" | "landcover", look: Pick<Look, "map_tiles" | "night_year" | "land_cover_year">): string {
  const lcYear = look.land_cover_year === "2020" ? "2020" : "2021";
  if (look.map_tiles === "online") {
    if (set === "landcover") return ONLINE.landcover.replace("{t}", lcYear === "2020" ? "esa-worldcover-map-10m-2020-v1_map" : "esa-worldcover-map-10m-2021-v2_map");
    if (set !== "night") return ONLINE[set];
    const [layer, t] = look.night_year === "latest" ? ["VIIRS_SNPP_DayNightBand_ENCC", yesterday()] : ["VIIRS_Black_Marble", `${look.night_year}-01-01`];
    return ONLINE.night.replace("{layer}", layer).replace("{t}", t);
  }
  const origin = typeof location !== "undefined" ? location.origin : "";
  return `${origin}/api/v1/tiles/${set}/{z}/{x}/{y}${set === "night" ? `?t=${look.night_year}` : set === "landcover" ? `?t=${lcYear}` : ""}`;
}

// Height colours: sea depths in blues, then lowland green through brown to snow.
const RELIEF_COLOURS: ExpressionSpecification = ["interpolate", ["linear"], ["elevation"],
  -8000, "#0d2b4c", -5000, "#1b4a78", -2500, "#2f6ea3", -500, "#6aa6cf", -50, "#a8d1e7", -1, "#c4e2ef",
  0, "#6f9f63", 150, "#8fb878", 500, "#c7cf94", 1000, "#d9c48f", 1600, "#c49a6a", 2400, "#a07756", 3400, "#9a918a", 4800, "#f4f4f4"];
const GREY_COLOURS: ExpressionSpecification = ["interpolate", ["linear"], ["elevation"],
  -6000, "#a7b8c6", -1, "#d6e1ea", 0, "#ecebe6", 3000, "#f4f3ef"];

// The sea colour (the map's background) when no picture covers it: the page colour, or the
// globe's space look (lib/globe.ts). Night lights keep their own near-black.
const seas = new WeakMap<maplibregl.Map, string | null>();
// A map style's sea (lib/mapStyle: Deep Water, Signal) wins over the globe's and the page's.
const styleSeas = new WeakMap<maplibregl.Map, string | null>();
const seaColour = (m: maplibregl.Map) => styleSeas.get(m) || seas.get(m) || getComputedStyle(document.documentElement).getPropertyValue("--surface").trim() || "#fff";

export function refreshSea(m: maplibregl.Map, colour: string | null) {
  seas.set(m, colour);
  if (!m.getLayer("bg")) return;
  if (!m.getLayer(`${LOOK_PREFIX}night`)) m.setPaintProperty("bg", "background-color", seaColour(m));
  refreshFill(m);
}

export function setStyleSea(m: maplibregl.Map, colour: string | null) {
  styleSeas.set(m, colour);
  if (!m.getLayer("bg")) return;
  if (!m.getLayer(`${LOOK_PREFIX}night`)) m.setPaintProperty("bg", "background-color", seaColour(m));
  refreshFill(m);
}

// Per map: whether a picture is under the colours (so the colours fade and blanks clear).
const state = new WeakMap<maplibregl.Map, { picture: boolean; over: number; detail: boolean }>();

// The country fill's opacity, from whether map detail and a picture are on.
export function refreshFill(m: maplibregl.Map, change: Partial<{ picture: boolean; over: number; detail: boolean }> = {}) {
  const st = { picture: false, over: 0.55, detail: false, ...state.get(m), ...change };
  state.set(m, st);
  if (!m.getLayer("fill")) return;
  // The map detail's water would cover the sea in the picture: clear while a picture is on.
  // The globe's space look has its own dark sea, which the detail's water takes on too.
  for (const l of m.getStyle()?.layers ?? []) {
    if (!(l.id.startsWith("bm-") && l.id.endsWith("-water"))) continue;
    m.setPaintProperty(l.id, "fill-opacity", st.picture ? 0 : 1); // solid, so reaching coasts (below) never show through
    m.setPaintProperty(l.id, "fill-color", styleSeas.get(m) || seas.get(m) || getComputedStyle(document.documentElement).getPropertyValue("--map-water").trim() || "#c4e2ef");
  }
  // ...and so would its borders, beside ours (which stay on over a picture).
  for (const l of m.getStyle()?.layers ?? []) if (l.id.startsWith("bm-") && l.id.endsWith("-border")) m.setLayoutProperty(l.id, "visibility", st.picture ? "none" : "visible");
  const hasValue: ExpressionSpecification = ["==", ["typeof", ["get", "value"]], "number"];
  const k = st.picture ? st.over : 1;
  const stops: [number, number][] = st.detail ? [[3, 0.92], [6, 0.6], [9, 0.35], [13, 0.2]] : [[3, 1], [13, 1]];
  // With map detail (and no picture, which hides its water), the detail's own borders and coasts
  // take over from our outline as you zoom in: they are drawn from street-level data, so they
  // line up with the roads and water instead of sitting a little off them.
  if (m.getLayer("line")) {
    m.setPaintProperty("line", "line-opacity", reaching.get(m) ? 0 : st.detail && !st.picture ? LINE_FADE : 1);
  }
  if (!st.picture && !st.detail) { m.setPaintProperty("fill", "fill-opacity", 1); return; }
  const expr = ["interpolate", ["linear"], ["zoom"],
    ...stops.flatMap(([z, o]) => [z, st.picture ? ["case", hasValue, o * k, 0] : o])] as unknown as ExpressionSpecification;
  m.setPaintProperty("fill", "fill-opacity", expr);
}

const LINE_FADE = ["interpolate", ["linear"], ["zoom"], 4, 1, 5.5, 0] as unknown as ExpressionSpecification;

// Reaching coasts (lib/geo countryShapesReach): the country shapes run about 10 km out to sea
// and the map detail's water, drawn over them, cuts them at the real coast. An outline drawn
// from those shapes would trace that line out at sea (and across islands Natural Earth leaves
// out), so while they are on, the outlines on top are hidden: the white country border gets a
// copy under the water (only its land borders show, until the detail's own borders take over),
// and a hovered, picked or outlined country is shaded instead, which follows the real coast.
const OUTLINES = ["hover", "selected", "ov-depends", "ov-outline"];
const TINTS = ["line-under", ...OUTLINES.map((x) => `${x}-tint`)];
const reaching = new WeakMap<maplibregl.Map, boolean>();

export function setReaching(m: maplibregl.Map, on: boolean) {
  reaching.set(m, on);
  syncCoastLines(m);
}

const HOVERED: ExpressionSpecification = ["any", ["boolean", ["feature-state", "hover"], false], ["boolean", ["feature-state", "linked"], false]];

// Call again after changing the filter or colour of one of OUTLINES.
export function syncCoastLines(m: maplibregl.Map) {
  if (!m.getStyle()) return;
  const layers = m.getStyle().layers ?? [];
  const water = layers.find((l) => l.id.startsWith("bm-") && l.id.endsWith("-water"))?.id;
  const on = !!reaching.get(m) && !!water;
  for (const id of TINTS) if (m.getLayer(id)) m.removeLayer(id);
  const line = layers.find((l) => l.id === "line");
  if (on && line?.type === "line") m.addLayer({ ...line, id: "line-under", paint: { ...line.paint, "line-opacity": LINE_FADE } }, water);
  for (const id of OUTLINES) {
    const spec = layers.find((l) => l.id === id);
    if (!spec || spec.type !== "line") continue;
    m.setPaintProperty(id, "line-opacity", on ? 0 : 1);
    if (!on) continue;
    const colour = id === "hover" || id === "selected" ? (cssVar("--ink") || "#222") : spec.paint?.["line-color"] ?? "#222";
    const opacity = id === "hover" ? ["case", HOVERED, 0.14, 0] as ExpressionSpecification : id === "selected" ? 0.12 : 0.22;
    m.addLayer({ id: `${id}-tint`, type: "fill", source: "countries", ...(spec.filter ? { filter: spec.filter } : {}),
      paint: { "fill-color": colour as never, "fill-opacity": opacity } }, water);
  }
  refreshFill(m);
}

export function removeLook(m: maplibregl.Map) {
  if (m.getTerrain?.()) m.setTerrain(null);
  for (const l of m.getStyle()?.layers ?? []) if (l.id.startsWith(LOOK_PREFIX)) m.removeLayer(l.id);
  for (const s of Object.keys(m.getStyle()?.sources ?? {})) if (s.startsWith(LOOK_PREFIX)) m.removeSource(s);
  if (m.getLayer("bg")) m.setPaintProperty("bg", "background-color", seaColour(m));
  refreshFill(m, { picture: false });
}

// Put the chosen picture under the country layers ("fill" must be there). Returns its attribution.
export function addLook(m: maplibregl.Map, look: Look): string | null {
  removeLook(m);
  if (!m.getLayer("fill") || look.map_look === "plain") {
    if (m.getPitch() > 0 && !look.map_3d) m.easeTo({ pitch: 0 });
    return null;
  }
  const before = "fill";
  const raster = (set: "satellite" | "night" | "landcover", id: string, opacity = 1) => {
    m.addSource(id, { type: "raster", tiles: [tileUrl(set, look)], tileSize: 256, maxzoom: MAXZOOM[set], attribution: ATTRIBUTION[set] });
    m.addLayer({ id, type: "raster", source: id, paint: { "raster-opacity": opacity } }, before);
  };
  const dem = (id: string) => m.addSource(id, { type: "raster-dem", tiles: [tileUrl("relief", look)], tileSize: 256, maxzoom: MAXZOOM.relief,
    encoding: "terrarium", attribution: ATTRIBUTION.relief });
  const attributions: string[] = [];
  if (look.map_look === "night") {
    m.setPaintProperty("bg", "background-color", "#05070d");
    raster("night", `${LOOK_PREFIX}night`);
    attributions.push("Night lights: NASA Black Marble / VIIRS");
  }
  if (look.map_look === "landcover") {
    raster("landcover", `${LOOK_PREFIX}landcover`);
    attributions.push(`Land cover: ESA WorldCover ${look.land_cover_year === "2020" ? "2020" : "2021"}`);
  }
  if (look.map_look === "sharp") {
    // Outside New Zealand: Esri (looking only) or the 10 m EOX picture; LINZ's photos on top, inside New Zealand.
    if (look.sharp_outside_nz === "eox") raster("satellite", `${LOOK_PREFIX}satellite`);
    else {
      m.addSource(`${LOOK_PREFIX}esri`, { type: "raster", tiles: [ESRI_NOW], tileSize: 256, maxzoom: 19, attribution: ESRI_ATTRIBUTION });
      m.addLayer({ id: `${LOOK_PREFIX}esri`, type: "raster", source: `${LOOK_PREFIX}esri` }, before);
    }
    m.addSource(`${LOOK_PREFIX}aerial`, { type: "raster", tiles: [aerialTiles()], tileSize: 256, minzoom: 5, maxzoom: 21, bounds: NZ_BOUNDS, attribution: LINZ_ATTRIBUTION });
    m.addLayer({ id: `${LOOK_PREFIX}aerial`, type: "raster", source: `${LOOK_PREFIX}aerial` }, before);
    attributions.push(look.sharp_outside_nz === "eox" ? "Aerial: LINZ (NZ) · Sentinel-2 cloudless by EOX" : "Aerial: LINZ (NZ) · Esri World Imagery");
  }
  if (look.map_look === "satellite" || (look.map_look === "relief" && look.relief_style === "satellite")) {
    raster("satellite", `${LOOK_PREFIX}satellite`);
    attributions.push("Satellite: Sentinel-2 cloudless by EOX");
  }
  if (look.map_look === "relief") {
    dem(`${LOOK_PREFIX}dem`);
    if (look.relief_style !== "satellite") {
      m.addLayer({ id: `${LOOK_PREFIX}colour`, type: "color-relief", source: `${LOOK_PREFIX}dem`,
        paint: { "color-relief-color": look.relief_style === "grey" ? GREY_COLOURS : RELIEF_COLOURS } }, before);
    }
    m.addLayer({ id: `${LOOK_PREFIX}shade`, type: "hillshade", source: `${LOOK_PREFIX}dem`,
      paint: { "hillshade-exaggeration": look.relief_shading, "hillshade-illumination-direction": 315,
        "hillshade-shadow-color": "#2b2a33", "hillshade-highlight-color": "#ffffff", "hillshade-accent-color": "#3d3a45" } }, before);
    attributions.push("Relief: AWS Terrain Tiles");
  }
  if (look.map_3d) {
    dem(`${LOOK_PREFIX}terrain`);
    m.setTerrain({ source: `${LOOK_PREFIX}terrain`, exaggeration: look.map_3d_exaggeration });
    m.setMaxPitch(70);
    if (m.getPitch() < 20) m.easeTo({ pitch: 50 });
  } else if (m.getPitch() > 0) m.easeTo({ pitch: 0 });
  refreshFill(m, { picture: true, over: look.map_colours_over });
  return attributions.join(" · ");
}

// 3D buildings (Settings > Map > 3D buildings, when 3D is on): OpenStreetMap buildings from the online map detail
// stood up at their height. The local map files have no heights, so nothing is added with them.
const BUILDINGS_3D = "look3d-buildings";
export function syncBuildings(m: maplibregl.Map, on: boolean) {
  const has = !!m.getLayer(BUILDINGS_3D);
  const src = m.getSource("detail-online") ? "detail-online" : null;
  if (!on || !src) { if (has) m.removeLayer(BUILDINGS_3D); return; }
  if (has) return;
  const before = m.getLayer("line") ? "line" : undefined;
  m.addLayer({ id: BUILDINGS_3D, type: "fill-extrusion", source: src, "source-layer": "building", minzoom: 14,
    paint: {
      "fill-extrusion-color": cssVar("--map-building") || "#b9b4aa",
      "fill-extrusion-height": ["coalesce", ["get", "render_height"], 6],
      "fill-extrusion-base": ["coalesce", ["get", "render_min_height"], 0],
      "fill-extrusion-opacity": 0.85,
    } }, before);
}
