// Map overlays from the warehouse's layers table, and how the map draws each one:
// plate boundaries and faults as lines, volcanoes and earthquakes as dots, each
// with a line of text on hover. Fetched once per page and shared by every map.

import type { CircleLayerSpecification, ExpressionSpecification, FillLayerSpecification, LayerSpecification, LineLayerSpecification, SymbolLayerSpecification } from "maplibre-gl";
import { fuelColourExpr } from "@/lib/fuels";
import { metalColourExpr, metalName, metalUnit, STATUS_WORDS, tonnes } from "@/lib/mines";
import { boe, capacity, FIELD_STATUS_WORDS, fieldKindExpr, fieldKindName, fieldOutput, industryKindExpr, mboe, PLANT_COLOURS, steelRouteExpr, steelRouteName } from "@/lib/fields";
import { groupColor, planeColour, PLANE_GROUPS, SHIP_GROUPS } from "@/lib/mapIcons";
import { shipsAtQuery, shipsTooBigQuery } from "@/lib/ships";
import { get, getAbortable } from "@/lib/api";
import { readSettings } from "@/lib/settings";
import { ROUTE_DOMESTIC, ROUTE_INTL, routesQuery } from "@/lib/routes";
import { cssVar } from "@/lib/colors";
import { city3dColour, city3dFill, city3dLeast } from "@/lib/city3d";
import { mapMonthNow } from "@/lib/mapMonth";
import { aqiWords, MODEL_COLOURS } from "@/lib/weather";
import { EVENT_KIND, datedWindowQuery, fightingQuery, lookCloser, portWeeksQuery, SOURCE_NAME } from "@/lib/osint";
import { nightNow, withOffsets, zoneText } from "@/lib/timezones";
import { compact, dayText, timeText, utc } from "./format";
const STAGE_WORDS: Record<string, string> = { listed: "Listed", ground: "Ground broken", spreading: "Spreading", structures: "Structures up", settling: "Settling", working: "Lights on / working" };

export type MapLayerInfo = {
  layer_id: string; name: string; description: string; kind: "line" | "point"; feature_count: number;
  source_id: string; source_name: string | null;
};

let listed: Promise<MapLayerInfo[]> | null = null;
export function mapLayers(): Promise<MapLayerInfo[]> {
  listed ??= get<MapLayerInfo[]>("/layers").catch((e) => { listed = null; throw e; });
  return listed;
}

const features = new Map<string, Promise<GeoJSON.FeatureCollection>>();
// Stored dot layers over 5 MB (every hospital, every earthquake): the map asks for the area in view instead,
// biggest first (the server's /map/big-layers says which, once per visit).
let big: Promise<Set<string>> | null = null;
export const bigNow = new Set<string>();
// Dots sent for a big layer zoomed out to the whole world, when it is drawn as dots (hexagons need the usual 20,000)
export const bigCaps = { world: 4000 };
// Big layers whose dots carry a date and follow the Layers panel's time window.
export const DATED_BIG = new Set(["earthquakes"]);
export function bigLayers(): Promise<Set<string>> {
  if (!big) {
    big = get<{ layers: string[]; world_cap?: number }>("/map/big-layers").then((r) => {
      r.layers.forEach((l) => bigNow.add(l));
      if (r.world_cap) bigCaps.world = r.world_cap;
      return bigNow;
    })
      .catch(() => { big = null; return bigNow; });
  }
  return big;
}

export function layerData(id: string): Promise<GeoJSON.FeatureCollection> {
  if (!features.has(id)) {
    features.set(id, get<GeoJSON.FeatureCollection>(`/layers/${encodeURIComponent(id)}`)
      .catch((e) => { features.delete(id); throw e; }));
  }
  return features.get(id)!;
}

// fetch: "window" layers come from /geo/<id> for the area in view (rivers, basins, cables and
// pipelines are too big to send whole); "live" ones are asked for the area in view now and
// again while on (planes and ships). fill: drawn as areas (basins).
type Style = {
  paint: () => LineLayerSpecification["paint"] | CircleLayerSpecification["paint"] | FillLayerSpecification["paint"];
  legend: string; swatch: () => string; dot?: boolean; fill?: boolean; fetch?: "window" | "live";
  every?: number; // seconds between asks while on (live layers; a window layer too when set: night, time zones)
  // what a click on one shows: its card (geo features), the countries on a chokepoint's shores, or a card made
  // from the feature itself with "Look closer" links (located events, military planes)
  click?: "feature" | "chokepoint" | "here" | "camera" | "journey" | "historic" | "route"; // route: a route's or airport's card (routes flown) // historic: the place's own card (photos, visiting) // camera: the picture or video, in the card; journey: where a ship or plane came from and is going
  timed?: boolean; // asked again when the map's time window changes (the fighting layer)
  once?: boolean; // a "window" layer read once, whatever the view (the front line: one shape)
  // drawn as small shapes (lib/mapIcons.ts) turned to the heading, not dots: the symbol layer's layout
  symbol?: () => SymbolLayerSpecification["layout"];
  sortKey?: unknown[]; // dots: drawn in this order, highest on top (earthquakes: the biggest)
  filter?: () => unknown[]; // what is drawn (historic places: those standing in the map's year, from the map's global state)
};
// A ship shape's size by zoom, and (by default) by the ship's length: never smaller than before
// (boats up to about 60 m as they always were), then growing with the square root of the length to
// 1.5 times for 200 m and 2 times for 400 m, so the giants stand out without hiding the small ones.
function shipSize(byLength: boolean): ExpressionSpecification {
  const f = byLength
    ? ["interpolate", ["linear"], ["sqrt", ["max", 1, ["coalesce", ["get", "length_m"], 1]]], 7.7, 1, 14.1, 1.5, 20, 2]
    : 1;
  const at = (z: number, s: number) => [z, typeof f === "number" ? s : ["*", s, f]];
  return ["interpolate", ["linear"], ["zoom"], ...at(1, 0.45), ...at(5, 0.6), ...at(9, 0.8), ...at(12, 1)] as unknown as ExpressionSpecification;
}

// The MapLibre layer drawn for an overlay (lid: its layer id, also the source's id). The map adds it,
// and the Self check validates it against MapLibre's style rules, so both use exactly this.
export function layerSpec(id: string, lid: string): LayerSpecification {
  const style = LAYER_STYLE[id];
  const spec = specOf(style, lid);
  return style.filter ? { ...spec, filter: style.filter() } as LayerSpecification : spec;
}

function specOf(style: Style, lid: string): LayerSpecification {
  if (style.symbol) return { id: lid, type: "symbol", source: lid, layout: style.symbol(), paint: style.paint() as SymbolLayerSpecification["paint"] };
  if (style.fill) return { id: lid, type: "fill", source: lid, paint: style.paint() as FillLayerSpecification["paint"] };
  if (style.dot) return { id: lid, type: "circle", source: lid, paint: style.paint() as CircleLayerSpecification["paint"],
    ...(style.sortKey ? { layout: { "circle-sort-key": style.sortKey } as CircleLayerSpecification["layout"] } : {}) };
  return { id: lid, type: "line", source: lid, paint: style.paint() as LineLayerSpecification["paint"], layout: { "line-cap": "round", "line-join": "round" } };
}

// The Cameras layer's kinds and colours (lib/cameras.ts has the rest).
export const CAMERA_KIND: Record<string, { label: string; color: string }> = {
  traffic: { label: "Road", color: "#1c7ed6" },
  weather: { label: "Road weather", color: "#862e9c" },
  beach: { label: "Beach and coast", color: "#e8590c" },
  city: { label: "City", color: "#2b8a3e" },
  nature: { label: "Scenery", color: "#5c940d" },
};
// Who publishes each camera, for the Layers panel's switches and the camera card's credit line.
export const CAMERA_SOURCE: { id: string; label: string; name: string; page: string }[] = [
  { id: "nzta", label: "NZ highways", name: "NZ Transport Agency Waka Kotahi", page: "https://www.journeys.nzta.govt.nz/traffic-cameras/" },
  { id: "qld", label: "Queensland", name: "QLDTraffic, Queensland Government", page: "https://qldtraffic.qld.gov.au/" },
  { id: "nsw", label: "NSW", name: "Live Traffic NSW, Transport for NSW", page: "https://www.livetraffic.com/" },
  { id: "tfl", label: "London", name: "Powered by TfL Open Data", page: "https://tfl.gov.uk/traffic/status/" },
  { id: "caltrans", label: "California", name: "Caltrans", page: "https://quickmap.dot.ca.gov/" },
  { id: "finland", label: "Finland", name: "Fintraffic Digitraffic (CC BY 4.0)", page: "https://www.digitraffic.fi/en/road-traffic/" },
  { id: "windy", label: "Windy webcams", name: "Webcams provided by windy.com", page: "https://www.windy.com/webcams" },
  { id: "local", label: "Auckland clubs and beaches", name: "Webcams on their owners' own pages", page: "" },
];
// The map filter for the kinds, owners and offline cameras switched off in the Layers panel.
export function cameraFilter(hidden?: string): unknown[] | null {
  const off = (hidden ?? "").split(",").filter(Boolean);
  const kinds = off.filter((x) => x in CAMERA_KIND);
  const sources = off.filter((x) => CAMERA_SOURCE.some((s) => s.id === x));
  const parts: unknown[] = [];
  if (kinds.length) parts.push(["!", ["in", ["coalesce", ["get", "kind"], "traffic"], ["literal", kinds]]]);
  if (sources.length) parts.push(["!", ["in", ["coalesce", ["get", "source"], ""], ["literal", sources]]]);
  if (off.includes("offline")) parts.push(["!", ["boolean", ["get", "offline"], false]]);
  return parts.length ? ["all", ...parts] : null;
}
const riverWidth: ExpressionSpecification =
  ["interpolate", ["linear"], ["coalesce", ["get", "order"], ["get", "rank"], 5], 1, 3.2, 3, 1.8, 5, 0.8, 7, 0.4];
const zoomWidth = (w0: number, w5: number): ExpressionSpecification => ["interpolate", ["linear"], ["zoom"], 0, w0, 5, w5];

export const LAYER_STYLE: Record<string, Style> = {
  plate_boundaries: {
    legend: "Plate boundary", swatch: () => cssVar("--series-7"),
    paint: () => ({ "line-color": cssVar("--series-7"), "line-width": zoomWidth(1.2, 2.5), "line-opacity": 0.9 }),
  },
  active_faults: {
    legend: "Active fault", swatch: () => cssVar("--div-neg-2"),
    paint: () => ({ "line-color": cssVar("--div-neg-2"), "line-width": zoomWidth(0.5, 1.6), "line-opacity": 0.8 }),
  },
  volcanoes: {
    legend: "Volcano (darker: erupted since 1900)", swatch: () => cssVar("--series-2"), dot: true,
    paint: () => ({
      "circle-color": cssVar("--series-2"), "circle-radius": zoomWidth(2.5, 6),
      "circle-opacity": ["case", [">=", ["coalesce", ["get", "last"], -99999], 1900], 0.95, 0.4],
      "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 0.6,
    }),
  },
  earthquakes: {
    legend: "Earthquake, sized by magnitude (darker: 6 or more)", swatch: () => cssVar("--series-8"), dot: true,
    sortKey: ["coalesce", ["get", "mag"], 0],
    // Sized by magnitude and growing as you zoom in; small ones paler so the big ones stand out.
    paint: () => ({
      "circle-color": cssVar("--series-8"),
      "circle-opacity": ["interpolate", ["linear"], ["coalesce", ["get", "mag"], 6], 3, 0.35, 5.9, 0.45, 6, 0.6],
      "circle-radius": ["interpolate", ["linear"], ["zoom"],
        1, ["interpolate", ["linear"], ["coalesce", ["get", "mag"], 6], 3, 1.2, 4.5, 1.8, 6, 3, 7, 4.5, 8, 8, 9, 13],
        6, ["interpolate", ["linear"], ["coalesce", ["get", "mag"], 6], 3, 3, 4.5, 4.5, 6, 7, 7, 10, 8, 15, 9, 22]],
      "circle-stroke-color": cssVar("--series-8"), "circle-stroke-width": 0.6,
      "circle-stroke-opacity": ["interpolate", ["linear"], ["coalesce", ["get", "mag"], 6], 3, 0.4, 6, 0.9],
    }),
  },
  major_cities: {
    legend: "City of a million or more (capitals filled dark)", swatch: () => cssVar("--ink"), dot: true,
    paint: () => ({
      "circle-color": ["case", ["has", "capital"], cssVar("--ink"), cssVar("--surface")], "circle-opacity": 0.85,
      "circle-radius": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "population"], 0]], 0, 2, 1000, 3.5, 6000, 11],
      "circle-stroke-color": cssVar("--ink"), "circle-stroke-width": 1.1,
    }),
  },
  towns: {
    legend: "Town or city of 15,000 people or more, sized by people", swatch: () => cssVar("--ink-2"), dot: true, fetch: "window",
    paint: () => ({
      "circle-color": cssVar("--ink-2"), "circle-opacity": 0.7,
      "circle-radius": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "population"], 15000]], 120, 1.6, 1000, 3.5, 6000, 10],
      "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 0.4,
    }),
  },
  people_dots: {
    legend: "One dot for 10,000 people (1,000 when zoomed in); GHSL 2025", swatch: () => cssVar("--ink"), dot: true, fetch: "window",
    paint: () => ({
      "circle-color": cssVar("--ink"), "circle-opacity": 0.6,
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 1, 0.6, 5, 1, 9, 1.6],
    }),
  },
  pop_grid: {
    legend: "People in each square (GHSL 2025; 1°, 0.25° or 0.1° by zoom)", swatch: () => "#0b7285", dot: true, fetch: "window",
    paint: () => ({
      "circle-color": "#0b7285", "circle-opacity": 0.55,
      "circle-radius": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "people"], 0]], 0, 0.6, 1000, 3, 5000, 8, 20000, 16],
    }),
  },
  city_stress: {
    legend: "City stress score, 0 calm (green) to 10 most stressful (red)", swatch: () => "#e8590c", dot: true,
    paint: () => ({
      "circle-color": ["interpolate", ["linear"], ["coalesce", ["get", "score"], 5], 0, "#2f9e44", 3.5, "#94d82d", 5, "#fcc419", 6.5, "#f76707", 10, "#c92a2a"],
      "circle-opacity": 0.9, "circle-radius": zoomWidth(4, 8), "circle-stroke-color": cssVar("--ink"), "circle-stroke-width": 0.6,
    }),
  },
  transit_stations: {
    legend: "Metro and rail station", swatch: () => cssVar("--series-3"), dot: true,
    paint: () => ({
      "circle-color": cssVar("--series-3"), "circle-opacity": 0.85, "circle-radius": zoomWidth(1.2, 3.5),
      "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 0.4,
    }),
  },
  transit_lines: {
    legend: "Metro and rail line (its own colour where known)", swatch: () => cssVar("--series-3"),
    paint: () => ({
      "line-color": ["case", ["has", "color"], ["get", "color"],
        ["match", ["get", "ci"], 0, cssVar("--series-1"), 1, cssVar("--series-2"), 2, cssVar("--series-3"), 3, cssVar("--series-4"),
          4, cssVar("--series-5"), 5, cssVar("--series-6"), 6, cssVar("--series-7"), cssVar("--series-8")]],
      "line-width": ["interpolate", ["linear"], ["zoom"], 2, 0.6, 8, 2, 13, 4], "line-opacity": 0.9,
    }),
  },
  hospitals: {
    legend: "Hospital, sized by beds: solid likely hospital, pale unsure, ring likely clinic", swatch: () => cssVar("--div-neg-2"), dot: true,
    paint: () => ({
      "circle-color": cssVar("--div-neg-2"),
      "circle-opacity": ["match", ["get", "tier"], "clinic", 0, "unsure", 0.45, 0.85],
      "circle-radius": ["*", ["match", ["get", "tier"], "clinic", 0.75, 1],
        ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "beds"], 100]], 0, 1.8, 20, 3, 50, 7]],
      "circle-stroke-color": ["match", ["get", "tier"], "clinic", cssVar("--div-neg-2"), cssVar("--surface")],
      "circle-stroke-width": ["match", ["get", "tier"], "clinic", 1.2, 0.6],
    }),
  },
  military_bases: {
    legend: "Military, air or naval base", swatch: () => cssVar("--series-7"), dot: true,
    paint: () => ({
      "circle-color": cssVar("--series-7"), "circle-opacity": 0.85, "circle-radius": zoomWidth(2, 5),
      "circle-stroke-color": cssVar("--ink"), "circle-stroke-width": 0.6,
    }),
  },
  universities: {
    legend: "University, sized by students", swatch: () => cssVar("--series-5"), dot: true,
    paint: () => ({
      "circle-color": cssVar("--series-5"), "circle-opacity": 0.75,
      "circle-radius": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "students"], 5000]], 0, 2, 100, 3, 300, 8],
      "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 0.6,
    }),
  },
  storm_tracks: {
    legend: "Tropical storm track (darker red: stronger, category 1 to 5)", swatch: () => cssVar("--div-neg-3"),
    paint: () => ({
      "line-color": ["interpolate", ["linear"], ["coalesce", ["get", "cat"], 0], 0, cssVar("--series-1"), 2, cssVar("--series-6"), 5, cssVar("--div-neg-3")],
      "line-width": ["interpolate", ["linear"], ["coalesce", ["get", "cat"], 0], 0, 0.6, 5, 2.4], "line-opacity": 0.7,
    }),
  },
  storms_active: {
    legend: "Storm active now (NOAA IBTrACS, last days; darker red: stronger)", swatch: () => cssVar("--div-neg-3"),
    paint: () => ({
      "line-color": ["interpolate", ["linear"], ["coalesce", ["get", "cat"], 0], 0, cssVar("--series-1"), 2, cssVar("--series-6"), 5, cssVar("--div-neg-3")],
      "line-width": ["interpolate", ["linear"], ["coalesce", ["get", "cat"], 0], 0, 2, 5, 4], "line-opacity": 0.95,
    }),
  },
  // ---- hazards now and power (parked ideas, map layers)
  fires_now: {
    legend: "Fire seen from space in the last 24 hours (bigger: more fire power)", swatch: () => "#d9480f", dot: true,
    paint: () => ({ "circle-color": "#d9480f", "circle-opacity": 0.75, "circle-stroke-color": "#7a2100", "circle-stroke-width": 0.4,
      "circle-radius": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "frp"], 1]], 0, 1.6, 10, 3.5, 40, 8, 120, 14] }),
  },
  fires_week: {
    legend: "Fire seen from space in the last 7 days (MODIS; bigger: more fire power)", swatch: () => "#e8590c", dot: true,
    paint: () => ({ "circle-color": "#e8590c", "circle-opacity": 0.6, "circle-stroke-color": "#7a2100", "circle-stroke-width": 0.3,
      "circle-radius": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "frp"], 1]], 0, 1.4, 10, 3, 40, 7, 120, 12] }),
  },
  heat_now: {
    legend: "Big city forecast to reach 35 °C or more on 2+ of the next 5 days (darker: hotter)", swatch: () => "#c2255c", dot: true,
    paint: () => ({ "circle-color": cssVar("--surface"), "circle-radius": zoomWidth(5, 9),
      "circle-stroke-color": ["interpolate", ["linear"], ["coalesce", ["get", "peak"], 35], 35, "#f783ac", 40, "#c2255c", 45, "#6f0d33"],
      "circle-stroke-width": 3 }),
  },
  air_now: {
    legend: "Air this hour in big cities, US AQI: green good, yellow moderate, orange unhealthy for some, red unhealthy, purple very unhealthy",
    swatch: () => "#f59f00", dot: true,
    paint: () => ({ "circle-radius": zoomWidth(4, 8), "circle-opacity": 0.9, "circle-stroke-color": "#343a40", "circle-stroke-width": 0.6,
      "circle-color": ["step", ["coalesce", ["get", "us_aqi"], 0], "#40c057", 51, "#fcc419", 101, "#fd7e14", 151, "#e03131", 201, "#862e9c", 301, "#5c0f2e"] }),
  },
  forecast_skill: {
    legend: "Best forecast model lately in each city: blue ECMWF, red GFS, green ICON, purple UK Met Office, orange GEM, pink JMA, teal Météo-France, grey Open-Meteo best match; hollow: not enough checks yet",
    swatch: () => "#1c7ed6", dot: true,
    paint: () => ({ "circle-radius": zoomWidth(5, 9), "circle-stroke-color": "#343a40", "circle-stroke-width": 0.8,
      "circle-opacity": ["case", ["==", ["get", "best"], ""], 0, 0.95],
      "circle-color": ["match", ["get", "best"], ...Object.entries(MODEL_COLOURS).flat(), "#ced4da"] as unknown as ExpressionSpecification }),
  },
  coral_alerts: {
    legend: "Reef region under bleaching heat stress (NOAA Coral Reef Watch: watch, warning, alert 1, alert 2)", swatch: () => "#f08c00", fill: true,
    paint: () => ({ "fill-color": ["match", ["get", "level"], 1, "#ffe066", 2, "#f8c56a", 3, "#f08c00", 4, "#c92a2a", "#ced4da"],
      "fill-opacity": ["match", ["get", "level"], 0, 0.12, 0.5], "fill-outline-color": "#7a3b00" }),
  },
  nz_wastewater: {
    legend: "Wastewater test site, sized by people served: red rising, blue falling against the month before", swatch: () => "#c92a2a", dot: true,
    paint: () => ({
      "circle-color": ["case", ["!", ["to-boolean", ["get", "recent"]]], "#adb5bd", ["==", ["get", "change"], null], "#868e96",
        ["interpolate", ["linear"], ["get", "change"], -50, "#1c7ed6", -15, "#a5d8ff", 0, "#f1f3f5", 15, "#ffc9c9", 50, "#c92a2a"]],
      "circle-opacity": 0.9, "circle-stroke-color": "#495057", "circle-stroke-width": 0.8,
      "circle-radius": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "population"], 1000]], 0, 3, 300, 6, 1200, 14],
    }),
  },
  historic_places: {
    legend: "Castle, fort, palace, temple, tomb, pā or historic place, coloured by kind (grey: a ruin); click for photos and visiting",
    swatch: () => HISTORIC_COLOURS.castle, dot: true, fetch: "window", click: "historic", filter: historicFilter,
    sortKey: ["coalesce", ["get", "links"], 0],
    paint: () => ({
      "circle-color": historicColour(), "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 0.8,
      // in a past year, places with no known building year (shown only when asked for) are faint
      "circle-opacity": ["case", ["all", ["==", ["typeof", ["global-state", "year"]], "number"], ["!", ["has", "built"]]], 0.35, 0.9],
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 2, ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "links"], 0]], 0, 2.2, 8, 5],
        10, ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "links"], 0]], 0, 4, 8, 8]],
    }),
  },
  historic_outlines: {
    legend: "Castle, fort or historic building's outline (OpenStreetMap; from about a town's zoom), coloured by kind",
    swatch: () => HISTORIC_COLOURS.castle, fill: true, fetch: "window", click: "historic", filter: historicFilter,
    paint: () => ({ "fill-color": historicColour(), "fill-outline-color": historicColour(),
      "fill-opacity": ["interpolate", ["linear"], ["zoom"], 11, 0.5, 16, 0.35] }),
  },
  power_plants: {
    legend: "Power plant, sized by capacity, coloured by fuel", swatch: () => "#2b8a3e", dot: true,
    paint: () => ({
      "circle-color": fuelColourExpr(),
      "circle-opacity": 0.85, "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 0.6,
      "circle-radius": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "mw"], 10]], 0, 1.5, 10, 3, 30, 7, 80, 14],
    }),
  },
  power_sites: {
    legend: "Power plant grounds, coloured by kind of plant (OpenStreetMap; from about region zoom)", swatch: () => "#f59f00", fill: true, fetch: "window",
    paint: () => ({ "fill-color": fuelColourExpr(), "fill-outline-color": fuelColourExpr(),
      "fill-opacity": ["interpolate", ["linear"], ["zoom"], 6, 0.55, 12, 0.45, 15, 0.3] }),
  },
  power_links: {
    legend: "Electricity traded between countries in a year (thicker: more; hover for which way)", swatch: () => "#e8590c",
    paint: () => ({ "line-color": "#e8590c", "line-opacity": 0.8,
      "line-width": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "total"], 0]], 0, 0.8, 100, 3, 200, 7, 300, 12] }),
  },
  railways: {
    legend: "Railway (thicker: main lines)", swatch: () => "#7b2d26", fetch: "window",
    paint: () => ({ "line-color": "#7b2d26", "line-opacity": 0.85,
      "line-width": ["interpolate", ["linear"], ["zoom"], 2, ["match", ["get", "rank"], 1, 1.1, 0.6], 8, ["match", ["get", "rank"], 1, 2.4, 2, 1.6, 1.1]] }),
  },
  rail_freight: {
    legend: "Freight trains a week (thicker: more; colour: main kind of train; faint: fewer than 10 a year)", swatch: () => "#1c7ed6", fetch: "window",
    paint: () => ({
      "line-color": ["match", ["get", "main"], "Intermodal+Steel", "#1c7ed6", "Grain", "#e0a800", "Minerals", "#a5512b", "General Freight", "#2b8a3e", "#868e96"],
      "line-opacity": ["case", ["==", ["get", "rank"], 3], 0.35, 0.9],
      "line-width": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "per_week"], 0]], 0, 0.8, 3, 1.6, 10, 3.5, 20, 6.5],
    }),
  },
  power_lines: {
    legend: "Power line (solid: mapped; faint: predicted from night lights)", swatch: () => "#5f3dc4", fetch: "window",
    paint: () => ({ "line-color": "#5f3dc4", "line-width": ["interpolate", ["linear"], ["zoom"], 2, 0.5, 8, 1.6, 12, 2.6],
      "line-opacity": ["case", ["==", ["get", "rank"], 1], 0.85, 0.35] }),
  },
  antarctic_claims: {
    legend: "Antarctic claim (frozen by the 1959 treaty)", swatch: () => cssVar("--series-4"),
    paint: () => ({ "line-color": cssVar("--series-4"), "line-width": zoomWidth(1.2, 2.5), "line-opacity": 0.85, "line-dasharray": [3, 2] }),
  },
  antarctic_stations: {
    legend: "Antarctic research station", swatch: () => cssVar("--series-1"), dot: true,
    paint: () => ({
      "circle-color": cssVar("--series-1"), "circle-opacity": 0.9, "circle-radius": zoomWidth(2.5, 6),
      "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 0.8,
    }),
  },
  tide_gauges: {
    legend: "Tide gauge: sea rising faster (red) or slower (blue) than 3 mm a year", swatch: () => cssVar("--div-neg-2"), dot: true,
    paint: () => ({
      "circle-color": ["interpolate", ["linear"], ["coalesce", ["get", "trend30"], ["get", "trend"], 0],
        -3, cssVar("--div-pos-3"), 0, cssVar("--div-pos-1"), 3, cssVar("--surface-2"), 6, cssVar("--div-neg-2"), 10, cssVar("--div-neg-3")],
      "circle-radius": zoomWidth(2.5, 6), "circle-opacity": 0.9, "circle-stroke-color": cssVar("--ink-2"), "circle-stroke-width": 0.5,
    }),
  },
  // ---- land, cities and trees (PR 6)
  urban_centres: {
    legend: "City outline (darker: grew more since 1975)", swatch: () => cssVar("--series-5"), fill: true, fetch: "window", click: "feature",
    paint: () => ({ "fill-color": cssVar("--series-5"), "fill-outline-color": cssVar("--series-5"),
      "fill-opacity": ["interpolate", ["linear"], ["coalesce", ["get", "growth"], 0], 0, 0.15, 100, 0.35, 300, 0.6] }),
  },
  cities_3d: {
    legend: "City you can open in 3D (filled: with suburb figures); click one", swatch: () => city3dColour(), fill: true, fetch: "window",
    paint: () => city3dFill(),
  },
  street_trees: {
    legend: "Street or park tree (council list; from street level)", swatch: () => "#2d6a4f", dot: true, fetch: "window", click: "feature",
    paint: () => ({ "circle-color": "#2d6a4f", "circle-opacity": 0.8, "circle-radius": ["interpolate", ["linear"], ["zoom"], 12, 1.5, 17, 5],
      "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 0.4 }),
  },
  nz_land_change: {
    legend: "Land cover changed since the survey before (NZ LCDB)", swatch: () => "#c0392b", fill: true, fetch: "window", click: "feature",
    paint: () => ({ "fill-color": ["match", ["get", "to"], [1, 2, 5, 6], "#c0392b", [64], "#e67e22", [71, 68], "#27ae60", [69, 70], "#145a32",
      [40, 41], "#c5d86d", [30, 33], "#af7ac5", "#7f8c8d"], "fill-opacity": 0.6, "fill-outline-color": cssVar("--ink-2") }),
  },
  // ---- transport and trade, rivers, tourism (PR 4)
  rivers: {
    legend: "River, wider for more water (more appear as you zoom in)", swatch: () => cssVar("--series-1"), fetch: "window", click: "feature",
    paint: () => ({ "line-color": cssVar("--series-1"), "line-opacity": 0.75,
      // width by flow order (1 the Amazon, 7 a stream), thicker as you zoom in; MapLibre needs
      // "zoom" in a top-level interpolate, so the order's width sits inside each zoom stop
      "line-width": ["interpolate", ["linear"], ["zoom"], 1, ["*", 0.8, riverWidth], 6, ["*", 1.4, riverWidth]] }),
  },
  basins: {
    legend: "River basin (outlined; darker: shared by several countries)", swatch: () => cssVar("--series-1"), fill: true, fetch: "window", click: "feature",
    paint: () => ({ "fill-color": ["case", ["boolean", ["get", "transboundary"], false], cssVar("--series-1"), cssVar("--series-3")],
      "fill-opacity": 0.18, "fill-outline-color": cssVar("--series-1") }),
  },
  // Named shapes on the sea floor (GEBCO gazetteer): a dot and name for each; ridges' and trenches' lines and
  // seamounts' outlines are drawn from the same features by the map (WorldMap adds them with this layer).
  undersea_features: {
    legend: "Undersea feature (seamount, ridge, trench...), named; lines and outlines where mapped", swatch: () => "#6741d9", dot: true, fetch: "window",
    filter: () => ["==", ["geometry-type"], "Point"],
    paint: () => ({ "circle-color": ["match", ["get", "kind"], ["trench", "trough", "deep", "basin", "canyon", "canyons", "valley", "channel", "seachannel", "hole", "gap"], "#1864ab", "#6741d9"],
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 1, ["match", ["get", "rank"], 1, 3, 2], 6, ["match", ["get", "rank"], 1, 5, 3.5]],
      "circle-opacity": 0.9, "circle-stroke-color": "#ffffff", "circle-stroke-width": 0.8 }),
  },
  eez_lines: {
    legend: "Economic zone limits (200 nautical miles; darker: borders between countries' zones)", swatch: () => "#3b6ea5", fetch: "window",
    paint: () => ({ "line-color": ["case", ["boolean", ["get", "outer"], false], "#5f8fc4", "#2c4f7c"],
      "line-width": zoomWidth(0.8, 1.8), "line-opacity": 0.9 }),
  },
  arctic_routes: {
    legend: "Arctic sea route (open in summer and autumn; dashed)", swatch: () => "#2b8a9e", fetch: "window", once: true,
    paint: () => ({ "line-color": "#2b8a9e", "line-width": zoomWidth(1.4, 3), "line-opacity": 0.9, "line-dasharray": [3, 2] }),
  },
  sea_ice: {
    legend: "Sea ice in the month (NSIDC; dashed: the 1981-2010 middle edge for that month)", swatch: () => "#a9cde6", fill: true, fetch: "window", once: true,
    paint: () => ({ "fill-color": "#c3dcee", "fill-opacity": 0.85, "fill-antialias": false }),
    filter: () => ["==", ["get", "kind"], "ice"],
  },
  borders_then: {
    legend: "Borders of the time (CShapes 2.0, 1886-2019)", swatch: () => "#6b4f2a", fetch: "window", once: true,
    paint: () => ({ "line-color": "#6b4f2a", "line-width": zoomWidth(0.7, 1.6), "line-opacity": 0.85 }),
    filter: () => ["!=", ["geometry-type"], "Point"], // the Point features are its names (WorldMap draws them)
  },
  timezones: {
    legend: "Time zone, coloured by its offset from UTC now (blue behind, red ahead; labels say hours, DST: daylight saving)", swatch: () => "#f46d43", fill: true, fetch: "window", every: 600,
    paint: () => ({
      "fill-color": ["interpolate", ["linear"], ["coalesce", ["get", "offset"], 0],
        -12, "#5e4fa2", -8, "#3288bd", -4, "#66c2a5", 0, "#e6f598", 4, "#fdae61", 8, "#f46d43", 12, "#d53e4f", 14, "#9e0142"],
      // alternate hours a little stronger, so neighbouring zones stand apart
      "fill-opacity": ["case", ["==", ["%", ["floor", ["coalesce", ["get", "offset"], 0]], 2], 0], 0.38, 0.25],
      "fill-outline-color": cssVar("--ink-2"),
    }),
  },
  // ---- Natural Earth extras (connector natural_earth). Names sit at label points the API adds (props.at_label);
  // WorldMap adds each layer's names, dashed lines and outlines beside the layer drawn here.
  // First peoples (connectors/first_peoples.py). Land handed over: in Then mode only cessions signed by the
  // year shown, those of the last ten years brighter; on today's map every cession, darker the earlier.
  land_cessions: {
    legend: "Native land handed over to the US, by treaty or law (Royce); in Then mode those signed by the year shown, the last ten years brighter",
    swatch: () => "#b5482b", fill: true, fetch: "window", click: "here",
    filter: () => ["case", ["==", ["typeof", YEAR], "number"], ["<=", ["coalesce", ["get", "year"], 9999], YEAR], true],
    paint: () => ({
      "fill-color": ["case", ["==", ["typeof", YEAR], "number"],
        ["case", ["<", ["-", YEAR, ["coalesce", ["get", "year"], 0]], 10], "#e8835f", "#9c3a22"],
        ["interpolate", ["linear"], ["coalesce", ["get", "year"], 1850], 1784, "#5c1f12", 1830, "#9c3a22", 1860, "#d9653f", 1894, "#f4b183"]],
      "fill-opacity": 0.55, "fill-outline-color": "#5c1f12" }) as unknown as FillLayerSpecification["paint"],
  },
  native_territories: {
    legend: "Traditional territory of an Indigenous people (Native Land Digital; overlaps where lands were shared; not legal boundaries)",
    swatch: () => "#2f6f9f", fill: true, fetch: "window", click: "here",
    paint: () => ({ "fill-color": ["case", ["==", ["coalesce", ["get", "color"], ""], ""], "#2f6f9f", ["get", "color"]],
      "fill-opacity": 0.16, "fill-outline-color": ["case", ["==", ["coalesce", ["get", "color"], ""], ""], "#2f6f9f", ["get", "color"]] }) as FillLayerSpecification["paint"],
  },
  native_languages: {
    legend: "Where an Indigenous language was spoken (Native Land Digital)", swatch: () => "#7a4fa0", fill: true, fetch: "window", click: "here",
    paint: () => ({ "fill-color": ["case", ["==", ["coalesce", ["get", "color"], ""], ""], "#7a4fa0", ["get", "color"]],
      "fill-opacity": 0.14, "fill-outline-color": "#7a4fa0" }) as FillLayerSpecification["paint"],
  },
  native_treaties: {
    legend: "Area covered by a treaty with Indigenous nations (Native Land Digital)", swatch: () => "#d9932b", fill: true, fetch: "window", click: "here",
    paint: () => ({ "fill-color": "#d9932b", "fill-opacity": 0.14, "fill-outline-color": "#8a5a12" }) as FillLayerSpecification["paint"],
  },
  dplace_societies: {
    legend: "A people as recorded, mostly 1850-1950 (D-PLACE): farming amber, hunting red, fishing blue, gathering green, herding brown, mixed grey",
    swatch: () => FOOD_COLOURS.farming, dot: true, click: "here",
    paint: () => ({ "circle-color": ["match", ["get", "food"], ...Object.entries(FOOD_COLOURS).flat(), "#adb5bd"] as unknown as ExpressionSpecification,
      "circle-radius": zoomWidth(3, 7), "circle-opacity": 0.9, "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 0.7 }),
  },
  native_lands: {
    legend: "Reservation, trust land or reserve today (US Census; Natural Resources Canada); the big ones zoomed out, the rest closer in",
    swatch: () => "#1f6f78", fill: true, fetch: "window", click: "here",
    paint: () => ({ "fill-color": ["match", ["get", "country"], "CAN", "#2a9d8f", "#1f6f78"], "fill-opacity": 0.45,
      "fill-outline-color": "#0f3f45" }) as FillLayerSpecification["paint"],
  },
  ne_disputed: {
    legend: "Disputed area (hatched; dashed: disputed border line)", swatch: () => "#c92a2a", fill: true, fetch: "window", click: "feature",
    filter: () => ["==", ["geometry-type"], "Polygon"],
    paint: () => ({ "fill-color": "#c92a2a", "fill-opacity": ["match", ["get", "kind"], "breakaway", 0.3, "lease", 0.12, 0.22], "fill-outline-color": "#c92a2a" }),
  },
  ne_subunits: {
    legend: "Part of a country (Scotland, Greenland, the Chathams...)", swatch: () => "#7a5c2e", fetch: "window", click: "feature",
    filter: () => ["==", ["geometry-type"], "Polygon"],
    paint: () => ({ "line-color": "#7a5c2e", "line-width": ["interpolate", ["linear"], ["zoom"], 1, 0.7, 6, 1.6], "line-opacity": 0.85, "line-dasharray": [3, 2] }),
  },
  ne_lat_lines: {
    legend: "Equator, tropics, polar circles and the date line", swatch: () => "#3a6f94", fetch: "window", once: true,
    paint: () => ({ "line-color": "#3a6f94", "line-width": ["match", ["get", "kind"], "date", 1.4, 1], "line-opacity": 0.8, "line-dasharray": [2, 3] }),
  },
  ne_land_names: {
    legend: "Name of a range, desert, plain, peninsula or island", swatch: () => "#6b5a3a", dot: true, fetch: "window", click: "feature",
    symbol: () => ({ "text-field": ["get", "name"], "text-font": ["Noto Sans Regular"],
      "text-size": ["match", ["get", "rank"], 1, 13, 2, 12, 3, 11, 10.5] as unknown as ExpressionSpecification,
      "text-letter-spacing": ["match", ["get", "kind"], ["range", "desert", "plateau", "plain", "basin", "lowland", "tundra"], 0.12, 0.02] as unknown as ExpressionSpecification,
      "text-transform": ["match", ["get", "kind"], ["range", "desert", "plateau", "plain", "basin"], "uppercase", "none"] as unknown as ExpressionSpecification,
      "text-max-width": 8, "text-padding": 4, "symbol-sort-key": ["get", "rank"] as unknown as ExpressionSpecification }),
    paint: () => ({ "text-color": "#6b5a3a", "text-halo-color": cssVar("--surface"), "text-halo-width": 1.3 }) as never,
  },
  ne_sea_names: {
    legend: "Name of an ocean, sea, gulf, bay or strait", swatch: () => "#2b5e7e", dot: true, fetch: "window",
    symbol: () => ({ "text-field": ["get", "name"], "text-font": ["Noto Sans Regular"],
      "text-size": ["match", ["get", "rank"], 1, 14, 2, 12.5, 3, 11.5, 10.5] as unknown as ExpressionSpecification,
      "text-letter-spacing": ["match", ["get", "kind"], ["ocean", "sea"], 0.1, 0.03] as unknown as ExpressionSpecification,
      "text-max-width": 8, "text-padding": 4, "symbol-sort-key": ["get", "rank"] as unknown as ExpressionSpecification }),
    paint: () => ({ "text-color": "#2b5e7e", "text-halo-color": cssVar("--surface"), "text-halo-width": 1.2 }) as never,
  },
  ne_peaks: {
    legend: "Peak, with its height (darker: higher; blue: below sea level)", swatch: () => "#5a4426", dot: true, fetch: "window", click: "feature",
    sortKey: ["coalesce", ["get", "elevation"], 0],
    paint: () => ({ "circle-color": ["case", ["<", ["coalesce", ["get", "elevation"], 0], 0], "#1864ab",
      ["interpolate", ["linear"], ["coalesce", ["get", "elevation"], 0], 0, "#b08d57", 3000, "#7a5c2e", 6000, "#3d2b14"]],
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 1, 2.5, 6, 4], "circle-opacity": 0.95,
      "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 0.8 }),
  },
  ne_lakes: {
    legend: "Lake (darker: reservoir; green-grey: salt lake)", swatch: () => "#4a90c2", fill: true, fetch: "window", click: "feature",
    filter: () => ["==", ["geometry-type"], "Polygon"],
    paint: () => ({ "fill-color": ["match", ["get", "kind"], "reservoir", "#3d7fb3", "salt lake", "#9fb8a3", "#7fb6dc"],
      "fill-opacity": 0.9, "fill-outline-color": "#3d7fb3" }),
  },
  ne_ice: {
    legend: "Glacier or ice shelf", swatch: () => "#a9cde6", fill: true, fetch: "window", click: "feature",
    filter: () => ["==", ["geometry-type"], "Polygon"],
    paint: () => ({ "fill-color": ["match", ["get", "kind"], "ice shelf", "#e3f0fa", "#f4f9fd"], "fill-opacity": 0.92, "fill-outline-color": "#6fa3c8" }),
  },
  ne_reefs: {
    legend: "Reef", swatch: () => "#e8590c", fetch: "window", click: "feature",
    paint: () => ({ "line-color": "#e8590c", "line-width": ["interpolate", ["linear"], ["zoom"], 3, 0.8, 7, 1.8], "line-opacity": 0.85, "line-dasharray": [1, 1.2] }),
  },
  ne_playas: {
    legend: "Dry salt lake or salt flat", swatch: () => "#d8c79e", fill: true, fetch: "window", click: "feature",
    filter: () => ["==", ["geometry-type"], "Polygon"],
    paint: () => ({ "fill-color": "#e6dbbd", "fill-opacity": 0.85, "fill-outline-color": "#a88f5a" }),
  },
  ne_roads: {
    legend: "Main road (thicker: main highways)", swatch: () => "#b5651d", fetch: "window", click: "feature",
    paint: () => ({ "line-color": "#b5651d", "line-opacity": ["match", ["get", "rank"], 1, 0.9, 2, 0.75, 0.55],
      "line-width": ["interpolate", ["linear"], ["zoom"], 2, ["match", ["get", "rank"], 1, 1, 0.5], 7, ["match", ["get", "rank"], 1, 2.6, 2, 1.7, 1]] }),
  },
  ne_ferries: {
    legend: "Ferry route (fainter: seasonal)", swatch: () => "#1d5f8a", fetch: "window", click: "feature",
    paint: () => ({ "line-color": "#1d5f8a", "line-width": ["interpolate", ["linear"], ["zoom"], 2, 1, 7, 2.2],
      "line-opacity": ["case", ["boolean", ["get", "seasonal"], false], 0.45, 0.9], "line-dasharray": [3, 2] }),
  },
  night: {
    legend: "Night now (darker: twilight over, then full night)", swatch: () => "#0b1d3a", fill: true, fetch: "window", once: true, every: 60,
    paint: () => ({ "fill-color": "#0b1d3a", "fill-opacity": 0.11, "fill-antialias": false }),
  },
  airspace: {
    legend: "Flight information region (whose air traffic control covers it; each region as you zoom in)", swatch: () => "#6a4fc2", fill: true, fetch: "window",
    paint: () => ({ "fill-color": "#6a4fc2", "fill-opacity": ["case", ["==", ["get", "rank"], 1], 0.05, 0.02], "fill-outline-color": "#6a4fc2" }),
  },
  waterways: {
    legend: "Inland waterway ships use", swatch: () => cssVar("--series-4"), fetch: "window", click: "feature",
    paint: () => ({ "line-color": cssVar("--series-4"), "line-width": ["interpolate", ["linear"], ["zoom"], 1, 1, 6, 2.6], "line-opacity": 0.9 }),
  },
  cables: {
    legend: "Undersea cable (its own colour)", swatch: () => cssVar("--series-6"), fetch: "window", click: "feature",
    paint: () => ({ "line-color": ["coalesce", ["get", "color"], cssVar("--series-6")], "line-width": zoomWidth(1, 2.2), "line-opacity": 0.85 }),
  },
  gas_pipelines: {
    legend: "Gas pipeline (dashed: not built yet)", swatch: () => cssVar("--series-2"), fetch: "window", click: "feature",
    paint: () => ({ "line-color": cssVar("--series-2"), "line-width": zoomWidth(1, 2.4),
      "line-opacity": ["case", ["<=", ["coalesce", ["get", "rank"], 3], 1], 0.95, 0.45] }),
  },
  oil_pipelines: {
    legend: "Oil pipeline", swatch: () => cssVar("--series-7"), fetch: "window", click: "feature",
    paint: () => ({ "line-color": cssVar("--series-7"), "line-width": zoomWidth(1, 2.4),
      "line-opacity": ["case", ["<=", ["coalesce", ["get", "rank"], 3], 1], 0.95, 0.45] }),
  },
  shipping_lanes: {
    legend: "Shipping lane (thicker: busier)", swatch: () => cssVar("--series-1"),
    paint: () => ({ "line-color": cssVar("--series-1"), "line-opacity": 0.55,
      "line-width": ["match", ["get", "rank"], 1, 2.2, 2, 1.2, 0.6] }),
  },
  ports: {
    legend: "Port, sized by ship calls a year", swatch: () => cssVar("--series-1"), dot: true,
    paint: () => ({
      "circle-color": cssVar("--series-1"), "circle-opacity": 0.75,
      "circle-radius": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "calls"], 0]], 0, 1.8, 50, 4, 150, 10],
      "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 0.6,
    }),
  },
  port_pressure: {
    legend: "Port, ships against normal (red: fewer, blue: more; larger: busier)", swatch: () => cssVar("--div-neg-2"), dot: true,
    fetch: "window", once: true, timed: true,
    paint: () => ({
      "circle-color": ["case", ["!=", ["typeof", ["get", "vs_normal"]], "number"], cssVar("--muted"),
        ["interpolate", ["linear"], ["coalesce", ["get", "vs_normal"], 0], -40, cssVar("--div-neg-3"), -15, cssVar("--div-neg-1"), 0, cssVar("--surface-2"), 15, cssVar("--div-pos-1"), 40, cssVar("--div-pos-3")]],
      "circle-opacity": 0.85,
      "circle-radius": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "weekly"], 0]], 0, 2, 5, 3.5, 15, 7, 40, 12],
      "circle-stroke-color": cssVar("--ink-2"), "circle-stroke-width": 0.5,
    }),
  },
  ports_all: {
    legend: "Port (World Port Index)", swatch: () => cssVar("--muted"), dot: true,
    paint: () => ({
      "circle-color": cssVar("--ink-2"), "circle-opacity": 0.6,
      "circle-radius": ["match", ["get", "size"], "large", 4, "medium", 3, 2],
    }),
  },
  chokepoints: {
    legend: "Shipping chokepoint, sized by ships a day", swatch: () => cssVar("--div-neg-2"), dot: true, click: "chokepoint",
    paint: () => ({
      "circle-color": cssVar("--div-neg-2"), "circle-opacity": 0.8,
      "circle-radius": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "daily"], 10]], 0, 4, 5, 7, 12, 14],
      "circle-stroke-color": cssVar("--ink"), "circle-stroke-width": 1,
    }),
  },
  airports: {
    legend: "Airport (larger: large airport)", swatch: () => cssVar("--place-airport"), dot: true,
    paint: () => ({
      "circle-color": cssVar("--place-airport"), "circle-opacity": 0.8,
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 0, ["match", ["get", "size"], "large", 2.5, 1.2], 5, ["match", ["get", "size"], "large", 6, 3]],
      "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 0.5,
    }),
  },
  cable_landings: {
    legend: "Cable landing point", swatch: () => cssVar("--series-6"), dot: true,
    paint: () => ({ "circle-color": cssVar("--series-6"), "circle-radius": zoomWidth(1.5, 4), "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 0.5 }),
  },
  lng_terminals: {
    legend: "LNG terminal (hollow: not built yet)", swatch: () => cssVar("--series-2"), dot: true,
    paint: () => ({
      "circle-color": ["case", ["==", ["get", "status"], "operating"], cssVar("--series-2"), cssVar("--surface")],
      "circle-radius": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "capacity"], 1]], 0, 3, 5, 9],
      "circle-stroke-color": cssVar("--series-2"), "circle-stroke-width": 1.4,
    }),
  },
  refineries: {
    legend: "Oil refinery, sized by crude capacity: gold simple, blue cracking, dark deep conversion (can run heavy, sour crude); hollow: closed or idle",
    swatch: () => "#3b4a6b", dot: true,
    paint: () => {
      const kind = ["match", ["get", "kind"], "simple", "#c9a227", "cracking", "#6f8fb8", "deep", "#3b4a6b", "#868e96"] as unknown as ExpressionSpecification;
      const open = ["==", ["coalesce", ["get", "status"], "running"], "running"] as unknown as ExpressionSpecification;
      return {
        "circle-color": ["case", open, kind, cssVar("--surface")] as ExpressionSpecification, "circle-opacity": 0.9,
        "circle-stroke-color": ["case", open, cssVar("--surface"), kind] as ExpressionSpecification, "circle-stroke-width": ["case", open, 0.8, 1.6] as ExpressionSpecification,
        "circle-radius": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "kbd"], 20]], 0, 2.5, 10, 4.5, 20, 8, 40, 15],
      };
    },
  },
  heritage_sites: {
    legend: "World Heritage site (red ring: in danger)", swatch: () => cssVar("--series-3"), dot: true,
    paint: () => ({
      "circle-color": ["match", ["get", "type"], "natural", cssVar("--series-3"), "mixed", cssVar("--series-5"), cssVar("--series-6")],
      "circle-radius": zoomWidth(2, 5), "circle-opacity": 0.85,
      "circle-stroke-color": ["case", ["has", "danger"], cssVar("--div-neg-3"), cssVar("--surface")],
      "circle-stroke-width": ["case", ["has", "danger"], 2, 0.5],
    }),
  },
  visited_sites: {
    legend: "Place with a million or more visitors a year", swatch: () => cssVar("--series-4"), dot: true,
    paint: () => ({
      "circle-color": cssVar("--series-4"), "circle-opacity": 0.8,
      "circle-radius": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "visitors"], 1e6]], 1000, 3, 5000, 9],
      "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 0.6,
    }),
  },
  live_planes: {
    legend: "Plane in the air now (OpenSky), shaped and coloured by type", swatch: () => "#1864ab", dot: true, fetch: "live", every: 60, click: "journey",
    symbol: () => ({
      "icon-image": ["match", ["get", "group"], ...PLANE_GROUPS.filter((g) => g.icon !== "wm-plane").flatMap((g) => [g.id, g.icon]), "wm-plane"] as unknown as ExpressionSpecification,
      "icon-size": ["interpolate", ["linear"], ["zoom"], 1, 0.5, 5, 0.65, 9, 0.85, 12, 1] as unknown as ExpressionSpecification,
      "icon-rotate": ["coalesce", ["get", "heading"], 0] as unknown as ExpressionSpecification,
      "icon-rotation-alignment": "map", "icon-allow-overlap": true, "icon-ignore-placement": true,
    }),
    paint: () => ({ "icon-opacity": FADED_IF_OLD, "icon-color": planeColour(readSettings().plane_colour_by, "groups"), ...EMERGENCY_HALO(cssVar("--surface"), 1) }) as never,
  },
  live_ships: {
    legend: "Ship now (Open Waters AIS), coloured by kind, sized by length; faded: not heard lately (moved on along its way to the port it named, when known), or last known while live positions load", swatch: () => "#2b8a3e", dot: true, fetch: "live", every: 30, click: "journey",
    symbol: () => ({
      "icon-image": "wm-ship",
      "icon-size": shipSize(readSettings().ship_size_by_length !== false),
      "icon-rotate": ["coalesce", ["get", "heading"], 0] as unknown as ExpressionSpecification,
      "icon-rotation-alignment": "map", "icon-allow-overlap": true, "icon-ignore-placement": true,
    }),
    paint: () => ({ "icon-opacity": ["case", ["any", ["has", "quiet"], ["has", "stale"]], 0.4, 1], "icon-color": groupColor(SHIP_GROUPS, "#6b7785"), "icon-halo-color": ["case", ["boolean", ["get", "sanctioned"], false], "#c92a2a", cssVar("--surface")],
      "icon-halo-width": ["case", ["boolean", ["get", "sanctioned"], false], 2, 1] }) as never,
  },
  live_cameras: {
    legend: "Public camera: road (blue), road weather (purple), beach and coast (orange), city and scenery (green); hollow when offline",
    swatch: () => CAMERA_KIND.traffic.color, dot: true, fetch: "live", every: 300, click: "camera",
    paint: () => ({
      "circle-color": ["match", ["get", "kind"], ...Object.entries(CAMERA_KIND).flatMap(([k, v]) => [k, v.color]), "#868e96"] as unknown as ExpressionSpecification,
      "circle-opacity": ["case", ["boolean", ["get", "offline"], false], 0, 0.9],
      "circle-radius": zoomWidth(2.2, 5),
      "circle-stroke-color": ["case", ["boolean", ["get", "offline"], false],
        ["match", ["get", "kind"], ...Object.entries(CAMERA_KIND).flatMap(([k, v]) => [k, v.color]), "#868e96"] as unknown as ExpressionSpecification, cssVar("--surface")],
      "circle-stroke-width": ["case", ["boolean", ["get", "offline"], false], 1.2, 0.6],
    }),
  },
  your_notes: {
    legend: "Your note (Mine > Notes)", swatch: () => "#8a6d1f", dot: true, fetch: "live", every: 600, click: "here",
    paint: () => ({ "circle-color": "#8a6d1f", "circle-radius": 6, "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 1.5 }),
  },
  // ---- congestion (Transport > Congestion)
  live_trains: {
    legend: "Train now (operators' live feeds), pointing the way it is going: green on time, amber 2-5 min late, red 5+ min, grey not given",
    swatch: () => "#2b8a3e", dot: true, fetch: "live", every: 30, click: "here",
    symbol: () => ({
      "icon-image": "wm-train",
      "icon-size": ["interpolate", ["linear"], ["zoom"], 6, 0.45, 10, 0.7, 13, 1, 16, 1.4] as unknown as ExpressionSpecification,
      "icon-rotate": ["coalesce", ["get", "heading"], 0] as unknown as ExpressionSpecification,
      "icon-rotation-alignment": "map", "icon-allow-overlap": true, "icon-ignore-placement": true,
    }),
    paint: () => ({
      "icon-color": ["case", ["!=", ["typeof", ["get", "delay_min"]], "number"], "#868e96",
        ["<", ["get", "delay_min"], 2], "#2b8a3e", ["<", ["get", "delay_min"], 5], "#f08c00", "#c92a2a"] as unknown as ExpressionSpecification,
      "icon-halo-color": cssVar("--surface"), "icon-halo-width": 1,
    }) as never,
  },
  count_sites: {
    legend: "Road counting site, sized by vehicles a day; red busier than the eight weeks before, blue quieter", swatch: () => cssVar("--ink-2"), dot: true,
    fetch: "window", once: true, click: "here",
    paint: () => ({
      "circle-color": ["case", ["!=", ["typeof", ["get", "vs_normal"]], "number"], cssVar("--ink-2"),
        ["interpolate", ["linear"], ["get", "vs_normal"], -15, cssVar("--div-pos-3"), -5, cssVar("--div-pos-1"), 0, cssVar("--surface-2"), 5, cssVar("--div-neg-1"), 15, cssVar("--div-neg-3")]],
      "circle-radius": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "vehicles"], 0]], 0, 2, 100, 4, 300, 8, 450, 12],
      "circle-stroke-color": cssVar("--ink-2"), "circle-stroke-width": 0.5, "circle-opacity": 0.9,
    }),
  },
  airport_busy: {
    legend: "Airport, sized by flights a day; busiest hour against its limit (or its own record): green under 75%, amber 75-95%, red 95%+",
    swatch: () => "#f08c00", dot: true, fetch: "window", once: true, click: "here",
    paint: () => ({
      "circle-color": ["case", ["!=", ["typeof", ["get", "use"]], "number"], "#868e96",
        ["<", ["get", "use"], 75], "#2b8a3e", ["<", ["get", "use"], 95], "#f08c00", "#c92a2a"] as unknown as ExpressionSpecification,
      "circle-radius": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "per_day"], 0]], 0, 3, 10, 5, 30, 10, 45, 14],
      "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 1, "circle-opacity": 0.9,
    }),
  },
  // ---- detail from the OSINT communities
  conflict_events: {
    legend: "Fighting and unrest in the time window (UCDP, ACLED): bigger for more deaths; red fighting, purple civilians killed, blue protests",
    swatch: () => "#c92a2a", dot: true, fetch: "window", click: "here", timed: true,
    paint: () => ({
      "circle-color": ["match", ["get", "kind"], ...Object.entries(EVENT_KIND).flatMap(([k, v]) => [k, v.color]), "#868e96"] as unknown as ExpressionSpecification,
      "circle-opacity": ["case", ["==", ["get", "group"], "unrest"], 0.55, 0.75],
      "circle-radius": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "deaths"], 0]], 0, 2.4, 3, 4, 10, 8, 30, 15],
      "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 0.5,
    }),
  },
  front_line: {
    legend: "Land held by Russia in Ukraine (DeepState, latest day; War trackers has the date slider)", swatch: () => "#c92a2a", fill: true, fetch: "window", once: true,
    paint: () => ({ "fill-color": "#c92a2a", "fill-opacity": 0.22, "fill-outline-color": "#8a1c1c" }),
  },
  routes_flown: {
    legend: "Routes flown between airports (OpenSky's daily list of every flight), wider for more flights a day; blue: domestic, purple: international, orange: the picked airport's",
    swatch: () => ROUTE_DOMESTIC, fetch: "window", click: "route", filter: () => ["==", ["get", "kind"], "route"],
    paint: () => ({
      "line-color": ["case", ["boolean", ["get", "focus"], false], "#e8590c", ["boolean", ["get", "intl"], false], ROUTE_INTL, ROUTE_DOMESTIC] as unknown as ExpressionSpecification,
      "line-opacity": ["case", ["boolean", ["get", "focus"], false], 0.85, 0.35] as unknown as ExpressionSpecification,
      "line-width": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "per_day"], 1]], 1, 0.8, 3, 2.5, 8, 6] as unknown as ExpressionSpecification,
    }),
  },
  routes_airports: {
    legend: "Airports on the routes flown, sized by flights a day; click one to pick it", swatch: () => "#1864ab", dot: true, fetch: "window", click: "route",
    filter: () => ["==", ["get", "kind"], "airport"],
    paint: () => ({
      "circle-color": ["case", ["boolean", ["get", "focus"], false], "#e8590c", cssVar("--surface")] as unknown as ExpressionSpecification,
      "circle-stroke-color": ["case", ["boolean", ["get", "focus"], false], "#e8590c", cssVar("--ink")] as unknown as ExpressionSpecification,
      "circle-stroke-width": 1,
      "circle-radius": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "per_day"], 1]], 1, 2, 10, 4.5, 30, 8] as unknown as ExpressionSpecification,
    }),
  },
  live_military: {
    legend: "Military plane now (adsb.lol; only those that broadcast)", swatch: () => "#2b8a3e", dot: true, fetch: "live", every: 60, click: "here",
    symbol: () => ({
      "icon-image": "wm-plane", "icon-size": ["interpolate", ["linear"], ["zoom"], 1, 0.36, 5, 0.55, 9, 0.8] as unknown as ExpressionSpecification,
      "icon-rotate": ["coalesce", ["get", "heading"], 0] as unknown as ExpressionSpecification,
      "icon-rotation-alignment": "map", "icon-allow-overlap": true, "icon-ignore-placement": true,
    }),
    paint: () => ({ "icon-opacity": FADED_IF_OLD, "icon-color": planeColour(readSettings().plane_colour_by, "#2b8a3e"), ...EMERGENCY_HALO(cssVar("--ink"), 0.8) }) as never,
  },
  // ---- official warnings
  weather_warnings: {
    legend: "Weather warning now (the weather service's own colour: yellow, orange, red; else by severity)", swatch: () => "#f08c00", fill: true,
    fetch: "live", every: 900, click: "here",
    paint: () => ({ "fill-color": ["coalesce", ["get", "colour"], "#f08c00"] as unknown as ExpressionSpecification,
      "fill-opacity": ["interpolate", ["linear"], ["coalesce", ["get", "level"], 1], 1, 0.25, 4, 0.45] as unknown as ExpressionSpecification,
      "fill-outline-color": ["coalesce", ["get", "colour"], "#f08c00"] as unknown as ExpressionSpecification }),
  },
  street_photos: {
    legend: "Street-level photo (Panoramax; Mapillary with a free token); zoom in to about a town", swatch: () => "#2f9e44", dot: true,
    fetch: "live", every: 600, click: "here",
    paint: () => ({ "circle-color": ["match", ["get", "source"], "Mapillary", "#05cb63", "#2f9e44"] as unknown as ExpressionSpecification,
      "circle-radius": zoomWidth(3, 6), "circle-opacity": 0.85, "circle-stroke-color": "#ffffff", "circle-stroke-width": 1 }),
  },
  wildlife: {
    legend: "Wildlife seen in the last 48 hours (whales and dolphins 7 days), by group (iNaturalist)", swatch: () => "#1c7ed6", dot: true,
    fetch: "live", every: 900, click: "here",
    paint: () => ({ "circle-color": ["coalesce", ["get", "colour"], "#1c7ed6"] as unknown as ExpressionSpecification,
      "circle-radius": zoomWidth(3, 6), "circle-opacity": 0.85, "circle-stroke-color": "#ffffff", "circle-stroke-width": 0.8 }),
  },
  radio: {
    legend: "Radio station (Radio Browser); click one to listen (nothing plays by itself)", swatch: () => "#ae3ec9", dot: true,
    fetch: "live", every: 3600, click: "here",
    paint: () => ({ "circle-color": "#ae3ec9", "circle-radius": zoomWidth(2.5, 5.5), "circle-opacity": 0.8,
      "circle-stroke-color": "#ffffff", "circle-stroke-width": 0.6 }),
  },
  satellites: {
    legend: "Satellites now, by group: space stations red, navigation blue, weather green, Earth imaging orange, Starlink grey, breakup debris red", swatch: () => "#e03131", dot: true,
    fetch: "live", every: 10, click: "here",
    paint: () => ({ "circle-color": ["coalesce", ["get", "colour"], "#e03131"] as unknown as ExpressionSpecification,
      "circle-radius": ["match", ["get", "group"], "stations", 6, "starlink", 1.6, 3] as unknown as ExpressionSpecification,
      "circle-opacity": ["case", ["get", "sunlit"], 0.95, 0.5] as unknown as ExpressionSpecification,
      "circle-stroke-color": "#ffffff", "circle-stroke-width": ["match", ["get", "group"], "stations", 1.5, "starlink", 0, 0.6] as unknown as ExpressionSpecification }),
  },
  // ---- satellite watches (Satellite > Dark ships, Disasters and events)
  radar_ships: {
    legend: "Ship seen by radar satellite (Global Fishing Watch, 3+ days old): grey had AIS; orange, possibly dark (deeper orange: surer)", swatch: () => "#e8590c", dot: true,
    fetch: "live", every: 3600, click: "here",
    paint: () => ({ "circle-color": ["coalesce", ["get", "colour"], "#868e96"] as unknown as ExpressionSpecification,
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 0, ["case", ["get", "matched"], 1.8, 3], 5, ["case", ["get", "matched"], 4, 7]] as unknown as ExpressionSpecification,
      "circle-opacity": ["case", ["get", "matched"], 0.55, 0.95] as unknown as ExpressionSpecification,
      "circle-stroke-color": "#ffffff", "circle-stroke-width": ["case", ["get", "matched"], 0, 1.2] as unknown as ExpressionSpecification }),
  },
  went_dark: {
    legend: "Where a ship this app saved went silent at sea (last 7 days): red, others still heard nearby; grey, probably out of receiver range", swatch: () => "#c92a2a", dot: true,
    fetch: "live", every: 1800, click: "here",
    paint: () => ({ "circle-color": "rgba(0,0,0,0)", "circle-radius": zoomWidth(3.5, 8),
      "circle-stroke-color": ["coalesce", ["get", "colour"], "#c92a2a"] as unknown as ExpressionSpecification, "circle-stroke-width": 2.2 }),
  },
  oil_slicks: {
    legend: "Possible oil slick seen by radar (SkyTruth Cerulean, last 60 days): darker, surer", swatch: () => "#343a40", fill: true,
    fetch: "live", every: 3600, click: "here",
    paint: () => ({ "fill-color": ["coalesce", ["get", "colour"], "#495057"] as unknown as ExpressionSpecification, "fill-opacity": 0.6,
      "fill-outline-color": "#f08c00" }),
  },
  disaster_events: {
    legend: "Disaster or big event: red and orange GDACS alerts, blue Copernicus EMS maps (last 3 months)", swatch: () => "#c92a2a", dot: true,
    fetch: "live", every: 3600, click: "here",
    paint: () => ({ "circle-color": ["coalesce", ["get", "colour"], "#1971c2"] as unknown as ExpressionSpecification,
      "circle-radius": zoomWidth(4, 8), "circle-opacity": 0.85, "circle-stroke-color": "#ffffff", "circle-stroke-width": 1.2 }),
  },
  // ---- satellite watches on land (Satellite > New buildings and bare ground, Field watch)
  building_changes: {
    legend: "Possible new building (blue), building gone (orange) or new bare ground (purple), from the yearly 10 m land cover maps; worked-out areas only", swatch: () => "#1c7ed6", dot: true,
    fetch: "live", every: 600, click: "here",
    paint: () => ({ "circle-color": ["coalesce", ["get", "colour"], "#1c7ed6"] as unknown as ExpressionSpecification,
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 8, ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "ha"], 1]], 0, 2, 3, 4, 10, 8],
        14, ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "ha"], 1]], 0, 5, 3, 10, 10, 20]] as unknown as ExpressionSpecification,
      "circle-opacity": ["match", ["get", "confidence"], "high", 0.9, "medium", 0.7, 0.45] as unknown as ExpressionSpecification,
      "circle-stroke-color": "#ffffff", "circle-stroke-width": 1 }),
  },
  watched_fields: {
    legend: "Your watched fields: orange, possibly bare or a sudden drop; green, greener than usual; grey, nothing flagged", swatch: () => "#2b8a3e", fill: true,
    fetch: "live", every: 1800, click: "here",
    paint: () => ({ "fill-color": ["coalesce", ["get", "colour"], "#868e96"] as unknown as ExpressionSpecification, "fill-opacity": 0.35,
      "fill-outline-color": ["coalesce", ["get", "colour"], "#868e96"] as unknown as ExpressionSpecification }),
  },
  // ---- the app's own watches as map layers (Layouts menu starters use them)
  lidar_coverage: {
    legend: "Laser surveys (NZ) by the year flown: orange before 2014, amber 2014-17, green 2018-21, blue 2022-25, purple 2026 on; darker where flown more than once", swatch: () => "#1971c2", fill: true,
    fetch: "live", every: 86400, click: "here",
    paint: () => ({ "fill-color": ["step", ["coalesce", ["get", "year"], 0], "#e8590c", 2014, "#f59f00", 2018, "#0ca678", 2022, "#1971c2", 2026, "#5f3dc4"] as unknown as ExpressionSpecification,
      "fill-opacity": 0.14, "fill-outline-color": "#1971c2" }),
  },
  my_zones: {
    legend: "Your watched zones: orange something changed at the last check, green no change, blue too cloudy, grey not checked yet", swatch: () => "#e8590c", fill: true,
    fetch: "live", every: 1800, click: "here",
    paint: () => ({ "fill-color": ["match", ["get", "state"], "changed", "#e8590c", "same", "#2b8a3e", "cloudy", "#1c7ed6", "#868e96"] as unknown as ExpressionSpecification,
      "fill-opacity": 0.25,
      "fill-outline-color": ["match", ["get", "state"], "changed", "#e8590c", "same", "#2b8a3e", "cloudy", "#1c7ed6", "#868e96"] as unknown as ExpressionSpecification }),
  },
  shipyards: {
    legend: "Shipyards by country (China orange, Korea teal, Japan purple, others grey), bigger with more hulls afloat at the last radar check; hollow not checked yet", swatch: () => "#d9480f", dot: true,
    fetch: "live", every: 3600, click: "here",
    paint: () => ({
      "circle-color": ["coalesce", ["get", "colour"], "#495057"] as unknown as ExpressionSpecification,
      "circle-opacity": ["case", ["has", "hulls"], 0.85, 0] as unknown as ExpressionSpecification,
      "circle-stroke-color": ["coalesce", ["get", "colour"], "#495057"] as unknown as ExpressionSpecification,
      "circle-stroke-width": 1.5,
      "circle-radius": ["interpolate", ["linear"], ["coalesce", ["get", "hulls"], 0], 0, 4, 4, 6, 16, 10, 40, 14] as unknown as ExpressionSpecification }),
  },
  projects_building: {
    legend: "Projects being built, by stage: grey listed, amber ground broken, orange spreading, red structures up, purple settling, green lights on; hollow finished", swatch: () => "#e8590c", dot: true,
    fetch: "live", every: 3600, click: "here",
    paint: () => ({
      "circle-color": ["match", ["get", "stage"], "ground", "#f59f00", "spreading", "#e8590c", "structures", "#c2255c", "settling", "#7048e8", "working", "#2b8a3e", "#adb5bd"] as unknown as ExpressionSpecification,
      "circle-opacity": ["case", ["==", ["get", "life"], "history"], 0, 0.9] as unknown as ExpressionSpecification,
      "circle-stroke-color": ["match", ["get", "stage"], "ground", "#f59f00", "spreading", "#e8590c", "structures", "#c2255c", "settling", "#7048e8", "working", "#2b8a3e", "#868e96"] as unknown as ExpressionSpecification,
      "circle-stroke-width": 1.5, "circle-radius": zoomWidth(3.5, 8) }),
  },
  maxar_pictures: {
    legend: "Maxar, Vantor and Planet pictures: red boxes first seen in the last 30 days, faint ones older", swatch: () => "#c92a2a", fill: true,
    fetch: "live", every: 3600, click: "here",
    paint: () => ({ "fill-color": ["case", ["boolean", ["get", "new"], false], "#c92a2a", "#868e96"] as unknown as ExpressionSpecification,
      "fill-opacity": ["case", ["boolean", ["get", "new"], false], 0.22, 0.08] as unknown as ExpressionSpecification,
      "fill-outline-color": ["case", ["boolean", ["get", "new"], false], "#c92a2a", "#868e96"] as unknown as ExpressionSpecification }),
  },
  big_events: {
    legend: "Big event: red while still being checked, grey once closed; bigger for stronger quakes; dark ring = news not looked at yet", swatch: () => "#e03131", dot: true,
    fetch: "live", every: 600, click: "here", sortKey: ["coalesce", ["get", "mag"], 5],
    paint: () => ({ "circle-color": ["case", ["boolean", ["get", "live"], false], "#e03131", "#868e96"] as unknown as ExpressionSpecification,
      "circle-radius": ["interpolate", ["linear"], ["coalesce", ["get", "mag"], 6], 4, 5, 6, 8, 8, 14] as unknown as ExpressionSpecification,
      "circle-opacity": 0.75,
      "circle-stroke-color": ["case", [">", ["coalesce", ["get", "new"], 0], 0], "#212529", "#ffffff"] as unknown as ExpressionSpecification,
      "circle-stroke-width": ["case", [">", ["coalesce", ["get", "new"], 0], 0], 2.5, 1] as unknown as ExpressionSpecification }),
  },
  renewables: {
    legend: "Solar farm (yellow, sized by area) or wind turbines (blue, sized by how many within about 5 km), seen from space up to mid 2024", swatch: () => "#f59f00", dot: true,
    fetch: "window", click: "here",
    paint: () => ({ "circle-color": ["match", ["get", "kind"], "wind", "#1c7ed6", "#f59f00"] as unknown as ExpressionSpecification,
      "circle-radius": ["match", ["get", "kind"], "wind", ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "turbines"], 1]], 1, 2, 5, 4, 15, 9],
        ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "ha"], 1]], 0, 1.8, 5, 3.5, 20, 9]] as unknown as ExpressionSpecification,
      "circle-opacity": 0.8, "circle-stroke-color": "#ffffff", "circle-stroke-width": 0.5 }),
  },
  gas_flares: {
    legend: "Gas flare seen from space, sized by gas burnt off in its latest year: red more than the year before, grey about the same or less",
    swatch: () => "#e8590c", dot: true, click: "here",
    paint: () => ({
      "circle-color": ["case", [">", ["coalesce", ["get", "bcm"], 0], ["*", 1.2, ["coalesce", ["get", "bcm_before"], 1e9]]], "#e03131", "#e8590c"] as unknown as ExpressionSpecification,
      "circle-radius": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "bcm"], 0]], 0, 1.6, 0.1, 3, 0.3, 6, 1, 13] as unknown as ExpressionSpecification,
      "circle-opacity": 0.8, "circle-stroke-color": "#ffffff", "circle-stroke-width": 0.4 }),
    sortKey: ["coalesce", ["get", "bcm"], 0],
  },
  mines: {
    legend: "Mine outlined from satellite pictures (about 2019), sized by area; the outlines say nothing of what is mined",
    swatch: () => "#8d6e63", dot: true, click: "here",
    paint: () => ({ "circle-color": "#8d6e63", "circle-opacity": 0.75,
      "circle-radius": ["interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "km2"], 0]], 0, 1.5, 1, 3.5, 4, 8, 10, 14] as unknown as ExpressionSpecification,
      "circle-stroke-color": "#ffffff", "circle-stroke-width": 0.4 }),
    sortKey: ["coalesce", ["get", "km2"], 0],
  },
  big_mines: {
    legend: "Named mine, coloured by its main metal and sized by output against the biggest mine of the same metal; hollow: closed, not yet built or no output figure",
    swatch: () => "#b5622d", dot: true, click: "here",
    paint: () => {
      const open = ["all", ["has", "size"], ["!", ["in", ["coalesce", ["get", "status"], "operating"], ["literal", ["closed", "being built", "project"]]]]] as unknown as ExpressionSpecification;
      return {
        "circle-color": ["case", open, metalColourExpr(), cssVar("--surface")] as ExpressionSpecification, "circle-opacity": 0.88,
        "circle-stroke-color": ["case", open, "#ffffff", metalColourExpr()] as ExpressionSpecification,
        "circle-stroke-width": ["case", open, 0.6, 1.6] as ExpressionSpecification,
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 1, ["+", 1.8, ["*", 7, ["coalesce", ["get", "size"], 0]]],
          6, ["+", 3, ["*", 14, ["coalesce", ["get", "size"], 0]]]] as unknown as ExpressionSpecification,
      };
    },
    sortKey: ["coalesce", ["get", "size"], 0],
  },
  big_fields: {
    legend: "Named oil or gas field, coloured by oil, gas or both and sized by output (oil and gas as barrels of oil equivalent) against the biggest field; hollow: shut, not yet producing or no output figure",
    swatch: () => "#7a4fa3", dot: true, click: "here",
    paint: () => {
      const open = ["all", ["has", "size"], ["!", ["in", ["coalesce", ["get", "status"], "producing"], ["literal", ["shut", "being built", "found"]]]]] as unknown as ExpressionSpecification;
      return {
        "circle-color": ["case", open, fieldKindExpr(), cssVar("--surface")] as ExpressionSpecification, "circle-opacity": 0.88,
        "circle-stroke-color": ["case", open, "#ffffff", fieldKindExpr()] as ExpressionSpecification,
        "circle-stroke-width": ["case", open, 0.6, 1.6] as ExpressionSpecification,
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 1, ["+", 1.8, ["*", 7, ["coalesce", ["get", "size"], 0]]],
          6, ["+", 3, ["*", 14, ["coalesce", ["get", "size"], 0]]]] as unknown as ExpressionSpecification,
      };
    },
    sortKey: ["coalesce", ["get", "size"], 0],
  },
  field_outlines: {
    legend: "Oil or gas field outline (Norway and the UK, from their regulators), coloured by oil, gas or both", swatch: () => "#7a4fa3", fill: true, fetch: "window",
    paint: () => ({ "fill-color": fieldKindExpr(), "fill-outline-color": fieldKindExpr(),
      "fill-opacity": ["match", ["get", "status"], "shut", 0.12, 0.3] as unknown as ExpressionSpecification }),
  },
  mine_outlines: {
    legend: "Mine outline from satellite pictures of about 2019 (pits, waste heaps, tailings, plants)", swatch: () => "#8d6e63", fill: true, fetch: "window",
    paint: () => ({ "fill-color": "#8d6e63", "fill-outline-color": "#5d4037", "fill-opacity": ["interpolate", ["linear"], ["zoom"], 7, 0.55, 14, 0.35] }),
  },
  industry_sites: {
    legend: "Steel works, cement works and oil and gas sites as OpenStreetMap maps their grounds (from about region zoom)", swatch: () => PLANT_COLOURS.steel, fill: true, fetch: "window",
    paint: () => ({ "fill-color": industryKindExpr(), "fill-outline-color": industryKindExpr(),
      "fill-opacity": ["interpolate", ["linear"], ["zoom"], 6, 0.55, 12, 0.45, 15, 0.3] }),
  },
  steel_plants: {
    legend: "Steel plant (GEM), coloured by how it makes steel and sized by capacity; hollow: not operating", swatch: () => PLANT_COLOURS.steel, dot: true,
    paint: () => {
      const open = ["==", ["coalesce", ["get", "status"], "operating"], "operating"] as unknown as ExpressionSpecification;
      return { "circle-color": ["case", open, steelRouteExpr(), cssVar("--surface")] as ExpressionSpecification, "circle-opacity": 0.88,
        "circle-stroke-color": ["case", open, "#ffffff", steelRouteExpr()] as ExpressionSpecification, "circle-stroke-width": ["case", open, 0.6, 1.4] as ExpressionSpecification,
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 1, ["+", 1.6, ["*", 6, ["coalesce", ["get", "size"], 0]]],
          6, ["+", 2.5, ["*", 12, ["coalesce", ["get", "size"], 0]]]] as unknown as ExpressionSpecification };
    },
    sortKey: ["coalesce", ["get", "size"], 0],
  },
  cement_plants: {
    legend: "Cement plant (GEM), sized by capacity; pale: grinding only (buys its clinker); hollow: not operating", swatch: () => PLANT_COLOURS.cement, dot: true,
    paint: () => {
      const open = ["==", ["coalesce", ["get", "status"], "operating"], "operating"] as unknown as ExpressionSpecification;
      const fill = ["match", ["get", "route"], "grinding", "#c9bfae", PLANT_COLOURS.cement] as unknown as ExpressionSpecification;
      return { "circle-color": ["case", open, fill, cssVar("--surface")] as ExpressionSpecification, "circle-opacity": 0.88,
        "circle-stroke-color": ["case", open, "#ffffff", PLANT_COLOURS.cement] as ExpressionSpecification, "circle-stroke-width": ["case", open, 0.6, 1.4] as ExpressionSpecification,
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 1, ["+", 1.6, ["*", 6, ["coalesce", ["get", "size"], 0]]],
          6, ["+", 2.5, ["*", 12, ["coalesce", ["get", "size"], 0]]]] as unknown as ExpressionSpecification };
    },
    sortKey: ["coalesce", ["get", "size"], 0],
  },
  datacentres: {
    legend: "Data centre (as mapped in OpenStreetMap; many are missing)", swatch: () => "#3b5bdb", dot: true,
    paint: () => ({ "circle-color": "#3b5bdb", "circle-radius": zoomWidth(2.2, 5), "circle-opacity": 0.85,
      "circle-stroke-color": "#ffffff", "circle-stroke-width": 0.6 }),
  },
  gps_jamming: {
    legend: "Planes with poor GPS accuracy today: green under 2%, amber 2-10%, red over 10% (5 or more planes)", swatch: () => "#e8930c", fill: true,
    fetch: "live", every: 600, click: "here",
    paint: () => ({ "fill-color": ["coalesce", ["get", "colour"], "#3b9b5a"] as unknown as ExpressionSpecification,
      "fill-opacity": ["interpolate", ["linear"], ["coalesce", ["get", "share"], 0], 0, 0.2, 0.1, 0.5, 0.5, 0.7] as unknown as ExpressionSpecification,
      "fill-outline-color": "rgba(255,255,255,0.6)" }),
  },
  companies: {
    legend: "Big company head office", swatch: () => cssVar("--series-6"), dot: true,
    paint: () => ({
      "circle-color": cssVar("--series-6"), "circle-opacity": 0.75, "circle-radius": zoomWidth(2.2, 5),
      "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 0.6,
    }),
  },
};

// Planes squawking 7700, 7600 or 7500: a thick red halo (Settings > Transport).
const EMERGENCY_HALO = (normal: string, width: number) => ({
  "icon-halo-color": ["case", ["has", "emergency"], "#e03131", normal] as unknown as ExpressionSpecification,
  "icon-halo-width": ["case", ["has", "emergency"], 3, width] as unknown as ExpressionSpecification,
});

// Live planes: faded while only a last known position (kept in this browser, or saved on the server).
const FADED_IF_OLD = ["case", ["any", ["has", "stale"], ["boolean", ["get", "saved"], false]], 0.45, 1] as unknown as ExpressionSpecification;

// A line under a live ship's or plane's popup when only its last known position is drawn.
const lastKnown = (p: Record<string, unknown>) => {
  if (p.stale) {
    const mins = Math.max(1, Math.round((Date.now() - Number(p.stale_at)) / 60_000));
    return `<br/><span class="muted">Last known position, ${mins} min ago; live position loading</span>`;
  }
  return p.saved ? "<br/><span class=\"muted\">Last saved position (not in the latest live answer)</span>" : "";
};

// Features of a "window" or "live" layer for the area in view.
// Asks that don't depend on the view (routes flown and its airports both read /routes/map) are shared while
// one is on its way: the speed test of 14 Dec 2026 saw the same 4 MB answer asked for twice at once.
const sharing = new Map<string, Promise<unknown>>();
function sharedGet<T>(path: string, signal?: AbortSignal): Promise<T> {
  let p = sharing.get(path) as Promise<T> | undefined;
  if (!p) {
    p = get<T>(path);
    sharing.set(path, p);
    const done = () => { if (sharing.get(path) === p) sharing.delete(path); };
    p.then(done, done);
  }
  if (!signal) return p;
  const mine = p;
  return new Promise<T>((resolve, reject) => {
    if (signal.aborted) { reject(new DOMException("Aborted", "AbortError")); return; }
    signal.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")), { once: true });
    mine.then(resolve, reject);
  });
}

// cap: at most this many of a big layer's dots (biggest first); the server's own cap when left out.
export function windowData(id: string, b: { west: number; south: number; east: number; north: number }, zoom: number, signal?: AbortSignal, cap?: number) {
  const r = (v: number) => Math.round(v * 100) / 100;
  const q = `west=${r(b.west)}&south=${r(b.south)}&east=${r(b.east)}&north=${r(b.north)}`;
  const path = id === "live_planes" ? `/live/planes?${q}${shipsAtQuery()}` : id === "live_ships" ? `/live/ships?${q}&zoom=${zoom.toFixed(1)}${shipsAtQuery()}${shipsTooBigQuery()}`
    : id === "live_military" ? `/live/military-planes?${q}`
    : id === "live_cameras" ? `/live/cameras?${q}`
    : id === "your_notes" ? `/notes/places?${q}`
    : id === "live_trains" ? `/live/trains?${q}`
    : id === "weather_warnings" ? `/live/warnings?${q}`
    : id === "gps_jamming" ? `/live/gpsjam?${q}`
    : id === "street_photos" ? `/live/street-photos?${q}`
    : id === "wildlife" ? `/live/wildlife?${q}`
    : id === "radio" ? `/live/radio?${q}`
    : id === "satellites" ? `/live/satellites?${q}`
    : id === "radar_ships" ? `/watch/radar-ships?${q}`
    : id === "went_dark" ? `/watch/went-dark?${q}`
    : id === "oil_slicks" ? `/watch/slicks?${q}`
    : id === "disaster_events" ? "/watch/events/layer"
    : id === "building_changes" ? `/watch/land/layer?${q}`
    : id === "watched_fields" ? "/watch/fields-layer"
    : id === "my_zones" ? "/watch/zones-geojson"
    : id === "lidar_coverage" ? "/lidar/coverage"
    : id === "projects_building" ? "/watch/projects-geojson"
    : id === "shipyards" ? "/watch/shipyards-geojson"
    : id === "maxar_pictures" ? "/watch/maxar-layer"
    : id === "big_events" ? "/bigevents/layer"
    : id === "count_sites" ? "/congestion/roads/sites"
    : id === "airport_busy" ? "/congestion/airports/map"
    : id === "conflict_events" ? `/osint/events?${q}&${fightingQuery()}&limit=${zoom < 3 ? 2500 : 6000}`
    : id === "front_line" ? "/osint/front/russia_ukraine"
    : id === "arctic_routes" ? "/map/arctic-routes"
    : id === "sea_ice" ? `/map/sea-ice?month=${mapMonthNow()}`
    : id === "borders_then" ? `/map/borders?month=${mapMonthNow()}&zoom=3`
    : id === "port_pressure" ? `/transport/pressure/map?${portWeeksQuery()}`
    : id === "routes_flown" || id === "routes_airports" ? `/routes/map?${routesQuery()}`
    : id === "cities_3d" ? `/map/cities-3d?${q}&zoom=${zoom.toFixed(1)}&least=${city3dLeast()}`
    : id === "people_dots" ? `/map/people-dots?${q}&zoom=${zoom.toFixed(1)}`
    : bigNow.has(id) ? `/layers/${encodeURIComponent(id)}/window?${q}&zoom=${zoom.toFixed(1)}${DATED_BIG.has(id) ? datedWindowQuery() : ""}${cap ? `&cap=${cap}` : ""}`
    : `/geo/${encodeURIComponent(id)}?${q}&zoom=${zoom.toFixed(1)}`;
  type Got = GeoJSON.FeatureCollection & { error?: string; note?: string; count?: number; capped?: boolean; loaded?: boolean; thinned?: number; total?: number };
  if (id === "night") return Promise.resolve(nightNow() as Got); // worked out here from the time
  const viewFree = !path.includes("west=");
  const got = viewFree ? sharedGet<Got>(path, signal) : signal ? getAbortable<Got>(path, signal) : get<Got>(path);
  return id === "timezones" ? got.then((fc) => withOffsets(fc) as Got) : got;
}

// What each kind of undersea feature is (the GEBCO / IHO standard terms, shortened).
const UNDERSEA_KIND: Record<string, string> = {
  seamount: "an undersea mountain rising 1,000 m or more from the sea floor", seamounts: "a group of undersea mountains",
  guyot: "a seamount with a flat top, once an island worn down by the waves", guyots: "a group of flat-topped seamounts",
  knoll: "an undersea hill rising less than 1,000 m", knolls: "a group of undersea hills", hill: "a small rise of the sea floor, under 500 m", hills: "a group of small rises",
  ridge: "a long, narrow rise of the sea floor (some are where plates pull apart)", rise: "a broad, gentle rise of the sea floor",
  trench: "a long, deep, narrow trough where one plate dives under another", trough: "a long, broad dip in the sea floor",
  plateau: "a broad, flat-topped rise standing above the sea floor around it", basin: "a large, bowl-shaped dip in the sea floor",
  "fracture zone": "a long line of ridges and troughs where the sea floor has slid sideways", zone: "a long band of broken sea floor",
  canyon: "a steep-sided valley cut into a continental slope", canyons: "a group of undersea canyons", valley: "a long dip in the sea floor",
  bank: "a raised area of the sea floor, shallow enough for ships to notice", reef: "rock or coral at or near the surface",
  shoal: "shallow ground, a danger to ships", escarpment: "a long, steep slope", spur: "a ridge running out from a larger rise",
  plain: "a flat, almost level area of deep sea floor", "abyssal plain": "a flat, almost level area of deep sea floor",
  fan: "a fan of mud and sand spread out at the foot of a slope", terrace: "a flat step on a slope",
  seachannel: "a long channel in the deep sea floor", channel: "a long channel in the sea floor", deep: "the deepest part of a trench or basin",
  gap: "a narrow break in a ridge", saddle: "a low point between two rises", caldera: "a collapsed volcanic crater under the sea",
  chain: "a line of seamounts", "seamount chain": "a line of seamounts", province: "an area of many similar features",
};

const num = (v: unknown, d = 0) => (typeof v === "number" ? v.toLocaleString(undefined, { maximumFractionDigits: d }) : "");

// How full a train is (GTFS Realtime occupancy, as the server names it).
const OCCUPANCY_LABEL: Record<string, string> = { empty: "Empty", many_seats: "Many seats free", few_seats: "Few seats free",
  standing: "Standing room only", crushed: "Crowded", full: "Full", not_accepting: "Not taking passengers", not_boardable: "Not for passengers" };
const OCCUPANCY_SHORT: Record<string, string> = { empty: "empty", many_seats: "seats", few_seats: "few seats", standing: "standing",
  crushed: "crowded", full: "full", not_accepting: "closed", not_boardable: "closed" };

// The text shown when the pointer is over one of a layer's features.
// Natural Earth extras' hover text (connector natural_earth).
const NE_DISPUTE: Record<string, string> = { claim: "Claimed by more than one country", breakaway: "Broke away, or its status is disputed",
  unclear: "Border not settled", lease: "Leased to another country", overlay: "A buffer or demilitarised zone", reference: "A reference line",
};
function neLabel(layer: string, p: Record<string, unknown>, esc: (v: unknown) => string): string {
  const src = "<br/><span class=\"muted\">Natural Earth</span>";
  const km2 = typeof p.area_km2 === "number" && p.area_km2 > 0 ? `${num(p.area_km2, p.area_km2 < 10 ? 1 : 0)} km²` : "";
  const kindWord = (k: unknown) => { const t = String(k ?? ""); return t ? t[0].toUpperCase() + t.slice(1) : ""; };
  if (layer === "ne_disputed") {
    if (p.line) return `<b>${esc(p.name)}</b> (disputed border line)<br/>${esc(NE_DISPUTE[String(p.kind)] ?? "Disputed")}${p.between ? ` · ${esc(p.between)}` : ""}${src}`;
    return `<b>${esc(p.name)}</b><br/>${esc(NE_DISPUTE[String(p.kind)] ?? "Disputed")}${p.note ? `<br/>${esc(p.note)}` : p.held_by ? `<br/>Held by ${esc(p.held_by)}` : ""}`
      + `${km2 ? `<br/>${km2}` : ""}${src}`;
  }
  if (layer === "ne_subunits") return `<b>${esc(p.name)}</b><br/>Part of ${esc(p.country)}${km2 ? ` · ${km2}` : ""}${src}`;
  if (layer === "ne_lat_lines") return `<b>${esc(p.name)}</b>${p.note ? `<br/>${esc(p.note)}` : ""}`;
  if (layer === "ne_land_names" || layer === "ne_sea_names") return `<b>${esc(p.name)}</b><br/>${esc(kindWord(p.kind))}${p.region ? ` · ${esc(p.region)}` : ""}${src}`;
  if (layer === "ne_peaks") return `<b>${esc(p.name)}</b><br/>${esc(kindWord(p.kind))}${typeof p.elevation === "number" ? ` · ${num(p.elevation)} m${p.elevation < 0 ? " (below sea level)" : ""}` : ""}${src}`;
  if (layer === "ne_lakes" || layer === "ne_ice" || layer === "ne_playas") {
    const what = layer === "ne_playas" ? "Dry salt lake" : kindWord(p.kind);
    return `<b>${esc(p.name || what)}</b>${p.name ? `<br/>${esc(what)}` : ""}${km2 ? `${p.name ? " · " : "<br/>"}${km2}` : ""}${src}`;
  }
  if (layer === "ne_reefs") return `<b>Reef</b>${typeof p.length_km === "number" ? `<br/>${num(p.length_km, 1)} km drawn here` : ""}${src}`;
  if (layer === "ne_roads") return `<b>${esc(p.kinds || "Road")}</b>${typeof p.length_km === "number" ? `<br/>${num(p.length_km)} km of road in this map square` : ""}${src}`;
  if (layer === "ne_ferries") return `<b>${esc(p.name || "Ferry route")}</b>${p.seasonal ? " (seasonal)" : ""}${typeof p.length_km === "number" ? `<br/>About ${num(p.length_km)} km` : ""}${src}`;
  return `<b>${esc(p.name)}</b>${src}`;
}

export const NATIVE_LAND_KIND: Record<string, string> = {
  reservation: "Reservation", "trust land": "Off-reservation trust land", "state reservation": "State reservation",
  "Oklahoma tribal area": "Oklahoma tribal area", reserve: "Reserve", settlement: "Settlement",
};

export function layerLabel(layer: string, p: Record<string, unknown>): string {
  const esc = (v: unknown) => String(v ?? "").replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);
  const more = "<br/><span class=\"muted\">Click for what depends on it</span>";
  if (layer === "cities_3d") return `<b>${esc(p.name)}</b> · ${compact(Number(p.people))} people`
    + `<br/><span class="muted">Click to go inside, in 3D${p.suburbs ? ", with suburb figures" : ""}</span>`;
  if (layer === "land_cessions") return `<b>${esc(p.tribes || "Land handed over")}</b><br/>Signed away ${esc(p.date || p.year)}${p.states ? ` · now ${esc(p.states)}` : ""}${typeof p.km2 === "number" ? ` · ${num(p.km2)} km²` : ""}`
    + "<br/><span class=\"muted\">Click for the treaty and the nations today</span>";
  if (layer === "native_territories" || layer === "native_languages" || layer === "native_treaties")
    return `<b>${esc(p.name)}</b><br/>${layer === "native_territories" ? "Territory" : layer === "native_languages" ? "Language area" : "Treaty area"} (Native Land Digital)`
      + "<br/><span class=\"muted\">Not legal or official boundaries</span>";
  if (layer === "dplace_societies") return `<b>${esc(p.name)}</b>${p.year ? ` <span class="muted">(as described about ${esc(p.year)})</span>` : ""}<br/>${esc(p.food_words || "Food not recorded")}`
    + `${p.settled ? `<br/>${esc(p.settled)}` : ""}<br/><span class="muted">D-PLACE Ethnographic Atlas · click for more</span>`;
  if (layer === "native_lands") return `<b>${esc(p.name)}</b><br/>${esc(NATIVE_LAND_KIND[String(p.kind)] ?? p.kind ?? "")}${typeof p.km2 === "number" ? ` · ${num(p.km2)} km²` : ""}`
    + `${typeof p.people === "number" ? `<br/>${num(p.people)} people (2020)` : ""}`;
  if (layer === "historic_places" || layer === "historic_outlines") {
    const yr = (y: unknown) => (typeof y === "number" ? (y < 0 ? `${-y} BC` : y < 1000 ? `AD ${y}` : String(y)) : "");
    const when = typeof p.built === "number" ? `built ${p.built_from === "era" ? "about " : ""}${yr(p.built)}${p.built_from === "osm" ? " (OpenStreetMap)" : p.built_from === "era" ? " (era start)" : ""}` : "year built not known";
    const state = p.state === "gone" ? `gone${typeof p.gone_y === "number" ? ` ${yr(p.gone_y)}` : ""}`
      : p.state === "ruin" ? `a ruin${typeof p.ruin_y === "number" && p.ruin_y < 9000 ? ` from ${yr(p.ruin_y)}` : " today"}` : "";
    return `<b>${esc(p.name)}</b><br/>${esc(HISTORIC_WORDS[String(p.kind)] ?? "Historic place")} · ${when}${state ? ` · ${state}` : ""}`
      + "<br/><span class=\"muted\">Click for photos then and now, and visiting</span>";
  }
  if (layer === "routes_flown") return `<b>${esc(p.a_name)} – ${esc(p.b_name)}</b> <span class="muted">${p.intl ? "international" : "domestic"}</span><br/>${num(p.per_day, Number(p.per_day) < 10 ? 1 : 0)} flights a day, both ways<br/><span class="muted">Click for the route: airlines, plane types, over time</span>`;
  if (layer === "routes_airports") return `<b>${esc(p.name)}</b>${p.iata ? ` (${esc(p.iata)})` : ""}<br/>${num(p.per_day, 0)} flights a day on these routes${typeof p.intl_per_day === "number" && typeof p.dom_per_day === "number" ? ` (${num(p.dom_per_day, Number(p.dom_per_day) < 10 ? 1 : 0)} domestic, ${num(p.intl_per_day, Number(p.intl_per_day) < 10 ? 1 : 0)} international)` : ""}${typeof p.to_focus === "number" ? `<br/>${num(p.to_focus, p.to_focus < 10 ? 1 : 0)} a day with the picked airport` : ""}<br/><span class="muted">Click to pick it and see where its flights go</span>`;
  if (layer === "rivers") return `${p.name ? `<b>${esc(p.name)}</b> (river)` : "<b>River</b>"}${typeof p.flow === "number" ? `<br/>${num(p.flow, p.flow < 10 ? 1 : 0)} m³/s at the end of this stretch` : ""}${typeof p.length === "number" ? ` · ${num(p.length)} km` : ""}`;
  if (layer === "basins") return `<b>${esc(p.name ?? "River basin")}</b><br/>${num(p.area)} km²${typeof p.flow === "number" ? ` · ${num(p.flow)} m³/s` : ""}`
    + `${p.transboundary ? "<br/>Shared by several countries" : ""}<br/><span class="muted">Click for its countries and people</span>`;
  if (layer === "waterways") return `<b>${esc(p.name)}</b> (waterway)${p.cemt ? `<br/>Class ${esc(p.cemt)}` : ""}${p.to ? `<br/>Ships go to ${esc(p.to)}` : ""}`;
  if (layer === "cables") return `<b>${esc(p.name)}</b> (undersea cable)${p.rfs ? `<br/>In service ${esc(p.rfs)}` : ""}${p.planned ? " (planned)" : ""}${more}`;
  if (layer === "gas_pipelines" || layer === "oil_pipelines") return `<b>${esc(p.name)}</b> (${layer === "gas_pipelines" ? "gas" : "oil"} pipeline)`
    + `${p.status ? `<br/>${esc(p.status)}` : ""}${more}`;
  if (layer === "undersea_features") {
    const kind = String(p.kind ?? "");
    const what = UNDERSEA_KIND[kind];
    return `<b>${esc(p.name)}</b><br/>${esc(kind ? kind[0].toUpperCase() + kind.slice(1) : "Undersea feature")}${what ? `: ${esc(what)}` : ""}`
      + "<br/><span class=\"muted\">GEBCO gazetteer of undersea feature names</span>";
  }
  if (layer.startsWith("ne_")) return neLabel(layer, p, esc);
  if (layer === "arctic_routes") return `<b>${esc(p.name)}</b><br/>Open: ${esc(p.open)}<br/>${esc(p.note)}${p.compare ? `<br/><span class="muted">${esc(p.compare)}</span>` : ""}`;
  if (layer === "sea_ice") return p.kind === "median" ? `<b>${esc(p.name)}</b><br/><span class="muted">Where the ice edge usually was this month, 1981-2010 (NSIDC)</span>`
    : `<b>${esc(p.name)}</b> (${p.hemi === "S" ? "Antarctic" : "Arctic"})<br/><span class="muted">Ocean with at least 15% ice cover, the month's average (NSIDC Sea Ice Index)</span>`;
  if (layer === "borders_then") return `<b>${esc(p.name)}</b>${p.cap ? ` · capital ${esc(p.cap)}` : ""}<br/>These borders ${esc(String(p.from ?? "").slice(0, 4))} to ${p.to ? esc(String(p.to).slice(0, 4)) : "2019 and after"}`
    + `${p.entity ? "" : "<br/><span class=\"muted\">A colony, province or territory</span>"}<br/><span class="muted">CShapes 2.0</span>`;
  if (layer === "eez_lines") return `<b>${esc(p.name)}</b><br/>${p.outer ? "Outer limit of an economic zone" : esc(p.type || "Border between economic zones")}`
    + `${p.eez1 && p.eez2 ? `<br/>${esc(p.eez1)} | ${esc(p.eez2)}` : ""}${typeof p.km === "number" ? ` · ${num(p.km)} km` : ""}`;
  if (layer === "airspace") return p.kind === "country"
    ? `<b>${esc(p.name)}</b><br/>Covered by its air traffic control${Array.isArray(p.firs) && p.firs.length ? `<br/><span class="muted">${esc((p.firs as string[]).slice(0, 6).join(", "))}${p.firs.length > 6 ? "…" : ""}</span>` : ""}`
    : `<b>${esc(p.name)}</b> (${esc(p.icao)})${p.country ? `<br/>${esc(p.country)}` : ""}<br/><span class="muted">Flight information region or sector (VATSIM)</span>`;
  if (layer === "shipping_lanes") return `<b>${esc(p.name)}</b>`;
  if (layer === "towns") return `<b>${esc(p.name)}</b>${typeof p.population === "number" ? `<br/>${num(p.population)} people` : ""}<br/><span class="muted">Click for more</span>`;
  if (layer === "pop_grid") return `<b>${typeof p.people === "number" ? num(p.people) : "?"} people</b><br/>in this ${esc(p.deg)}° square (GHSL, 2025)`;
  if (layer === "ports") return `<b>${esc(p.name)}</b> (port)${typeof p.calls === "number" ? `<br/>${num(p.calls)} ship calls in ${esc(p.year)}` : ""}`
    + (p.top ? `<br/>Biggest trade: ${esc(p.top)}` : "");
  if (layer === "port_pressure") return `<b>${esc(p.name)}</b> (port)${typeof p.vs_normal === "number" ? `<br/>${p.vs_normal > 0 ? "+" : ""}${num(p.vs_normal)}% against normal` : "<br/>Too few ships to judge"}`
    + `${typeof p.weekly === "number" ? `<br/>Usually ${num(p.weekly)} ships a week` : ""}${p.as_of ? `<br/><span class="muted">${p.from ? `${esc(p.from)} to ` : "Weeks to "}${esc(p.as_of)}</span>` : ""}`;
  if (layer === "ports_all") return `<b>${esc(p.name)}</b> (port)${p.size ? `<br/>Harbour: ${esc(p.size)}` : ""}${typeof p.depth === "number" ? ` · channel ${p.depth} m` : ""}`;
  if (layer === "chokepoints") return `<b>${esc(p.name)}</b>${typeof p.daily === "number" ? `<br/>${num(p.daily, 1)} ships a day${p.year ? ` in ${esc(p.year)}` : ""}` : ""}`
    + "<br/><span class=\"muted\">Click for the countries on its shores</span>";
  if (layer === "airports") return `<b>${esc(p.name)}</b>${p.iata ? ` (${esc(p.iata)})` : ""}${p.city ? `<br/>${esc(p.city)}` : ""}`;
  if (layer === "cable_landings") return `<b>${esc(p.name)}</b> (cable landing)`;
  if (layer === "lng_terminals") return `<b>${esc(p.name)}</b> (LNG ${esc(String(p.facility ?? "").toLowerCase() || "terminal")})`
    + `${p.status ? `<br/>${esc(p.status)}` : ""}${typeof p.capacity === "number" ? ` · ${p.capacity} Mt a year` : ""}`;
  if (layer === "gas_flares") return `<b>Gas flare</b>${p.country ? `, ${esc(p.country)}` : ""}<br/>${num(Number(p.bcm) * 1000, 0)} million m³ burnt off in ${esc(p.year)}`
    + (typeof p.bcm_before === "number" ? ` (${num(Number(p.bcm_before) * 1000, 0)} the year before)` : "");
  if (layer === "mines") return `<b>Mine</b>${p.country ? `, ${esc(p.country)}` : ""}<br/>${num(Number(p.ha), 0)} ha outlined (about 2019)`;
  if (layer === "big_mines") return `<b>${esc(p.name)}</b> (${esc(metalName(p.metal as string).toLowerCase())})${p.country ? `, ${esc(p.country)}` : ""}`
    + `${typeof p.output === "number" ? `<br/>${esc(tonnes(p.output, metalUnit(p.metal as string)))} in ${esc(p.year)}` : ""}`
    + `${p.owners ? `<br/>${esc(p.owners)}` : ""}${p.opened ? `<br/>Opened ${esc(p.opened)}${typeof p.years === "number" ? ` (${p.years} years${p.closed ? ", closed " + esc(p.closed) : ""})` : ""}` : ""}`;
  if (layer === "big_fields") return `<b>${esc(p.name)}</b> (${esc(fieldKindName(p.kind as string).toLowerCase())})${p.country ? `, ${esc(p.country)}` : ""}`
    + `${typeof p.boe_kbd === "number" ? `<br/>${esc(fieldOutput(p))} in ${esc(p.year)}${p.forecast ? " (expected)" : ""}` : ""}`
    + `${p.operator ? `<br/>Run by ${esc(p.operator)}` : ""}${p.found ? `<br/>Found ${esc(p.found)}${p.first ? `, first output ${esc(p.first)}` : ""}` : ""}`;
  if (layer === "field_outlines") return `<b>${esc(p.name)}</b> (${esc(fieldKindName(p.kind as string).toLowerCase())} field)${p.status ? `<br/>${esc(FIELD_STATUS_WORDS[String(p.status)] ?? p.status)}` : ""}`
    + `${p.operator ? `<br/>Run by ${esc(p.operator)}` : ""}${p.found ? `<br/>Found ${esc(p.found)}` : ""}`;
  if (layer === "mine_outlines") return `<b>Mine grounds</b><br/>${num(Number(p.ha), 0)} ha outlined (about 2019)`;
  if (layer === "industry_sites") return `<b>${esc(p.name)}</b><br/>${esc(String(p.kind ?? "").replace(/^./, (c) => c.toUpperCase()))} ${p.platform ? "platform" : "site"}`
    + `${p.operator ? `<br/>${esc(p.operator)}` : ""}${typeof p.ha === "number" ? `<br/>${num(p.ha, 1)} ha` : ""}`;
  if (layer === "steel_plants") return `<b>${esc(p.name)}</b> (steel)${p.country ? `, ${esc(p.country)}` : ""}<br/>${esc(steelRouteName(p.route as string))}`
    + `${typeof p.capacity === "number" ? `<br/>${esc(capacity(p.capacity, "steel"))}` : ""}${p.owners ? `<br/>${esc(p.owners)}` : ""}`
    + `${p.status && p.status !== "operating" ? `<br/>${esc(p.status)}` : ""}${p.opened ? `<br/>Opened ${esc(p.opened)}` : ""}`;
  if (layer === "cement_plants") return `<b>${esc(p.name)}</b> (cement)${p.country ? `, ${esc(p.country)}` : ""}`
    + `${p.route ? `<br/>${p.route === "grinding" ? "Grinding only (buys its clinker)" : "Makes its own clinker"}` : ""}`
    + `${typeof p.capacity === "number" ? `<br/>${esc(capacity(p.capacity, "cement"))}` : ""}${p.owners ? `<br/>${esc(p.owners)}` : ""}`
    + `${p.status && p.status !== "operating" ? `<br/>${esc(p.status)}` : ""}`;
  if (layer === "refineries") {
    const kinds: Record<string, string> = { simple: "Simple refinery (needs light, sweet crude)", cracking: "Cracking refinery", deep: "Deep conversion (coker: takes heavy, sour crude)" };
    const units = [["coking_kbd", "coker"], ["cracking_kbd", "cat cracker"], ["hydrocracking_kbd", "hydrocracker"]].filter(([k]) => typeof p[k] === "number")
      .map(([k, n]) => `${n} ${num(p[k] as number)}`).join(", ");
    const from = Array.isArray(p.imports_from) ? (p.imports_from as [string, number][]).map(([c, s]) => `${esc(c)} ${s}%`).join(", ") : "";
    return `<b>${esc(p.name)}</b><br/>${esc(kinds[String(p.kind)] ?? p.kind)}${typeof p.kbd === "number" ? `, ${num(p.kbd)} thousand barrels a day` : ""}`
      + `${p.status && p.status !== "running" ? `<br/><b>${p.status === "closed" ? `Closed${p.closed ? ` ${esc(p.closed)}` : ""}` : "Idle or barely running"}</b>` : ""}`
      + `${units ? `<br/><span class="muted">Units (thousand barrels a day): ${units}</span>` : ""}`
      + `${typeof p.imports_api === "number" ? `<br/>Crude imported${p.imports_year ? ` in ${esc(p.imports_year)}` : ""}: ${num(p.imports_kbd as number)} thousand barrels a day, ${p.imports_api}° API, ${p.imports_sulfur}% sulfur${from ? `<br/>From ${from}` : ""}` : ""}`
      + `${p.note ? `<br/>${esc(p.note)}` : ""}${p.placed === "town" ? `<br/><span class="muted">Placed at its town's centre</span>` : ""}`;
  }
  if (layer === "heritage_sites") return `<b>${esc(p.name)}</b><br/>World Heritage (${esc(p.type)}), ${esc(p.year)}${p.danger ? "<br/><b>In danger</b>" : ""}`;
  if (layer === "visited_sites") return `<b>${esc(p.name)}</b><br/>${num(p.visitors)} visitors${p.year ? ` (${esc(p.year)})` : ""}`;
  if (layer === "live_planes") return `<b>${esc(p.callsign ?? p.id)}</b>${p.airline ? ` ${esc(p.airline)}` : ""} (${esc(p.country)})${typeof p.altitude_m === "number" ? `<br/>${num(p.altitude_m)} m` : ""}`
    + `${typeof p.speed_kmh === "number" ? ` · ${num(p.speed_kmh)} km/h` : ""}${p.group && p.group !== "unknown" ? `<br/>${esc(PLANE_GROUPS.find((g) => g.id === p.group)?.label)}` : ""}`
    + (p.emergency ? `<br/><b style="color:#e03131">Squawking ${esc(p.squawk ?? "")}: ${esc(p.emergency)}</b>` : "")
    + lastKnown(p) + "<br/><span class=\"muted\">Click for where from and to</span>";
  if (layer === "street_photos") return `<b>Street photo</b> (${esc(p.source)})${p.taken ? `<br/>${esc(dayText(String(p.taken).slice(0, 10)))}` : ""}<br/><span class="muted">Click to see it</span>`;
  if (layer === "wildlife") return `<b>${esc(p.name)}</b><br/>${esc(p.group_label)}${p.seen ? `, ${esc(dayText(String(p.seen).slice(0, 10)))}` : ""}`;
  if (layer === "radar_ships") return p.matched ? `<b>Ship seen by radar, with AIS</b>${p.name ? `<br/>${esc(p.name)}` : ""}<br/>${esc(timeText(utc(String(p.when))))}`
    : `<b>Possible dark ship</b> (${esc(p.confidence)})<br/>Radar spot ${esc(timeText(utc(String(p.when))))}${typeof p.length_m === "number" ? `, about ${Math.round(p.length_m)} m` : ""}<br/><span class="muted">Click for why</span>`;
  if (layer === "went_dark") return `<b>${esc(p.name || `Ship ${p.mmsi}`)} went silent</b> (${esc(p.confidence)})<br/>Last heard ${esc(timeText(utc(String(p.last_heard))))}, silent ${esc(p.silent_hours)} hours`;
  if (layer === "oil_slicks") return `<b>Possible oil slick</b> (${esc(p.confidence)})<br/>${esc(timeText(utc(String(p.when))))}, ${esc(p.area_km2)} km²`;
  if (layer === "building_changes") return `<b>${esc(p.label)}</b> (${esc(p.confidence)})<br/>${esc(p.ha)} ha, since ${esc(p.year)}${p.was ? `, was ${esc(p.was)}` : ""}`;
  if (layer === "shipyards") return `<b>${esc(p.name)}</b>${typeof p.hulls === "number" ? `<br/>${p.hulls} hulls afloat (${esc(p.day)})` : ""}`;
  if (layer === "projects_building") return `<b>${esc(p.name)}</b><br/>${esc(STAGE_WORDS[String(p.stage)] ?? p.stage)}${p.life === "history" ? " (finished, history)" : ""}`;
  if (layer === "lidar_coverage") return `<b>${esc(p.title)}</b><br/>${esc(p.years)}${p.trees ? ", trees and ground" : ", bare ground only"}`;
  if (layer === "my_zones") return `<b>${esc(p.name)}</b><br/>${esc(p.summary || (p.state === "cloudy" ? "Too cloudy at the last check" : ""))}${p.day ? `<br/><span class="muted">Last check ${esc(p.day)}</span>` : ""}`;
  if (layer === "maxar_pictures") return `<b>${esc(p.title)}</b>${p.new ? " (new)" : ""}<br/>${esc(p.pictures)} ${esc(p.who ?? "Maxar")} pictures${p.last ? `, ${p.first && p.first !== p.last ? `${esc(p.first)} to ` : ""}${esc(p.last)}` : ""}`;
  if (layer === "big_events") return `<b>${esc(p.name)}</b><br/>${esc(p.kind_name)}${typeof p.mag === "number" ? ` M${p.mag.toFixed(1)}` : ""}${p.time ? `, ${esc(dayText(utc(String(p.time))))}` : ""}${p.live ? "" : " (closed)"}<br/><span class="muted">Click for the event screen</span>`;
  if (layer === "watched_fields") return `<b>${esc(p.name)}</b>${p.flag ? `<br/>${esc(p.flag)} (${esc(p.confidence)})` : ""}${typeof p.ndvi === "number" ? `<br/>Greenness ${p.ndvi.toFixed(2)} on ${esc(p.last)}` : ""}`;
  if (layer === "renewables") return p.kind === "wind" ? `<b>${esc(p.turbines)} wind turbine${p.turbines === 1 ? "" : "s"}</b><br/>First seen ${esc(p.first_year)}${p.year !== p.first_year ? `, newest ${esc(p.year)}` : ""}`
    : `<b>Solar farm</b>, ${esc(p.ha)} ha<br/>First seen ${esc(p.year)}${p.year === 2017 ? " (or before)" : ""}`;
  if (layer === "disaster_events") return `<b>${esc(p.label)}</b><br/>${esc(p.when ? dayText(String(p.when).slice(0, 10)) : "")}${p.alert ? `, ${esc(p.alert)} alert` : ""}`;
  if (layer === "radio") return `<b>${esc(p.name)}</b>${p.place ? `<br/>${esc(p.place)}` : ""}${p.tags ? `<br/><span class="muted">${esc(String(p.tags).split(",").slice(0, 3).join(", "))}</span>` : ""}`;
  if (layer === "satellites") return `<b>${esc(p.name)}</b><br/>${esc(p.group_label)}${typeof p.height_km === "number" ? `, ${num(p.height_km)} km up` : ""}`;
  if (layer === "datacentres") return `<b>${esc(p.name)}</b>${p.operator && p.operator !== p.name ? `<br/>${esc(p.operator)}` : ""}`;
  if (layer === "gps_jamming") return `<b>${esc(p.pct)}% of ${esc(p.planes)} planes</b> reported poor GPS accuracy (${esc(dayText(String(p.day)))}, UTC day)<br/><span class="muted">Click for the last 7 days</span>`;
  if (layer === "weather_warnings") return `<b>${esc(p.headline || p.event)}</b>${p.severity ? ` (${esc(String(p.severity).toLowerCase())})` : ""}`
    + `${p.area ? `<br/>${esc(String(p.area).slice(0, 120))}` : ""}${typeof p.expires === "number" ? `<br/>Until ${esc(new Date(p.expires * 1000).toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" }))}` : ""}`
    + `<br/><span class="muted">${esc(p.sender || p.source)} · click for the details</span>`;
  if (layer === "live_ships") return `<b>${esc(p.name ?? `Ship ${p.id}`)}</b>${p.group ? ` (${esc(SHIP_GROUPS.find((g) => g.id === p.group)?.label.toLowerCase())})` : ""}`
    + `${typeof p.speed_kn === "number" ? `<br/>${p.speed_kn} knots` : ""}${p.sanctioned ? "<br/><b style=\"color:#c92a2a\">On a sanctions list</b> (OpenSanctions)" : ""}${lastKnown(p)}<br/><span class="muted">Click for where from and to</span>`;
  if (layer === "live_trains") return `<b>${esc(p.line || p.label || "Train")}</b>${p.network ? ` (${esc(p.network)})` : ""}`
    + `${typeof p.delay_min === "number" ? `<br/>${p.delay_min <= 0 ? "On time" : `${num(p.delay_min, 1)} min late`}` : "<br/>Lateness not given"}`
    + (p.occupancy ? `<br/>${esc(OCCUPANCY_LABEL[String(p.occupancy)] ?? p.occupancy)}` : "")
    + (typeof p.cars === "number" ? ` · ${p.cars} carriages` : "")
    + "<br/><span class=\"muted\">Click for its path and line</span>";
  if (layer === "count_sites") return `<b>${esc(p.name)}</b>`
    + `${typeof p.vehicles === "number" ? `<br/>${num(p.vehicles)} vehicles a day last week` : ""}`
    + `${typeof p.vs_normal === "number" ? `<br/>${p.vs_normal > 0 ? "+" : ""}${num(p.vs_normal)}% against the 8 weeks before` : ""}`
    + `<br/><span class="muted">${esc(p.source_name ?? "")} · click for its hours and days</span>`;
  if (layer === "airport_busy") return `<b>${esc(p.name)}</b> (${esc(p.icao)})`
    + `${typeof p.per_day === "number" ? `<br/>${num(p.per_day)} flights a day` : ""}`
    + `${typeof p.peak_flights === "number" ? `<br/>Busiest hour ${num(p.peak_flights)} flights${typeof p.use === "number" ? `, ${num(p.use)}% of ${p.against === "limit" ? "its limit" : "its record"}` : ""}` : ""}`
    + "<br/><span class=\"muted\">Click for its busy hours</span>";
  if (layer === "your_notes") return `${p.title ? `<b>${esc(p.title)}</b><br/>` : ""}${esc(String(p.text ?? "").slice(0, 300))}`
    + "<br/><span class=\"muted\">Your note · Mine &gt; Notes</span>";
  if (layer === "live_cameras") return `<b>${esc(p.name)}</b>${p.direction ? ` (${esc(p.direction)})` : ""}`
    + `<br/>${esc(CAMERA_KIND[String(p.kind)]?.label ?? "Camera")}${p.offline ? " · offline" : ""}${p.about ? `<br/>${esc(String(p.about).slice(0, 90))}` : ""}`
    + "<br/><span class=\"muted\">Click for the latest picture</span>";
  if (layer === "conflict_events") {
    const k = EVENT_KIND[String(p.kind)];
    return `<b>${esc(k?.label ?? p.kind)}</b> · ${esc(p.day)}<br/>${esc(p.place ?? "")}${p.admin1 && p.admin1 !== p.place ? `, ${esc(p.admin1)}` : ""}`
      + (typeof p.deaths === "number" && p.deaths > 0 ? `<br/>${num(p.deaths)} killed` : "")
      + `<br/><span class="muted">${esc(SOURCE_NAME[String(p.source)] ?? p.source)} · click for more and Look closer links</span>`;
  }
  if (layer === "front_line") return `<b>Held by Russia</b> on ${esc(p.day)}${typeof p.area_km2 === "number" ? `<br/>${num(p.area_km2)} km²` : ""}<br/><span class="muted">DeepStateMap</span>`;
  if (layer === "live_military") return `<b>${esc(p.callsign || p.id)}</b>${p.type ? ` (${esc(p.type)})` : ""}${typeof p.altitude_m === "number" ? `<br/>${num(p.altitude_m)} m` : ""}`
    + (typeof p.speed_kmh === "number" ? ` · ${p.speed_kmh} km/h` : "") + lastKnown(p) + "<br/><span class=\"muted\">Military (adsb.lol)</span>";
  if (layer === "volcanoes") {
    const last = typeof p.last === "number" ? (p.last < 0 ? `${-p.last} BCE` : String(p.last)) : "unknown";
    return `<b>${esc(p.name)}</b> (volcano)<br/>${esc(p.type ?? "")}${p.country ? `, ${esc(p.country)}` : ""}<br/>Last eruption: ${last}`
      + (typeof p.elevation === "number" ? ` · ${Math.round(p.elevation)} m` : "");
  }
  if (layer === "earthquakes") {
    return `<b>Magnitude ${esc(p.mag)}</b> · ${esc(p.date)}<br/>${esc(p.name)}`
      + (typeof p.depth === "number" ? `<br/>Depth ${p.depth} km` : "") + (p.tsunami ? " · tsunami" : "")
      + `<br/><span class="muted">${p.src === "GeoNet" ? "GeoNet" : "USGS"}</span>`;
  }
  if (layer === "major_cities") {
    const pop = typeof p.population === "number" ? `${(p.population / 1e6).toFixed(p.population >= 1e7 ? 0 : 1)} million people` : "";
    return `<b>${esc(p.name)}</b>${p.capital ? " (capital)" : ""}<br/>${pop}<br/><span class="muted">Click for more</span>`;
  }
  if (layer === "city_stress") {
    return `<b>${esc(p.name)}</b>${p.country ? `, ${esc(p.country)}` : ""}<br/>City stress ${typeof p.score === "number" ? p.score.toFixed(1) : "–"} of 10`
      + ` · ${esc(p.rank)} of ${esc(p.of)}${p.parts !== 5 ? ` (${esc(p.parts)} of 5 parts)` : ""}<br/><span class="muted">Click for more</span>`;
  }
  if (layer === "storm_tracks") {
    const cat = typeof p.cat === "number" ? (p.cat > 0 ? `category ${p.cat}` : "tropical storm") : "";
    return `<b>${esc(p.name)}</b><br/>${esc(p.basin)} · strongest: ${cat}${typeof p.wind === "number" ? ` (${p.wind} knots)` : ""}${p.land ? "<br/>Reached land" : ""}`;
  }
  if (layer === "fires_now" || layer === "fires_week") return `<b>${num(p.n)} fire${p.n === 1 ? "" : "s"}</b> seen here${p.date ? ` (latest ${esc(p.date)})` : ""}`
    + (typeof p.frp === "number" ? `<br/>Fire power ${num(p.frp)} MW` : "");
  if (layer === "heat_now") return `<b>${esc(p.name)}</b><br/>Forecast high ${esc(p.peak)} °C on ${esc(p.day)}<br/>${esc(p.days)} of the next 5 days at 35 °C or more`;
  if (layer === "air_now") return `<b>${esc(p.name)}</b><br/>US air quality index ${esc(p.us_aqi)} (${esc(aqiWords(Number(p.us_aqi)))})`
    + `${typeof p.pm2_5 === "number" ? `<br/>PM2.5 ${p.pm2_5} µg/m³` : ""}${typeof p.pm10 === "number" ? ` · PM10 ${p.pm10}` : ""}`
    + `${typeof p.dust === "number" && p.dust > 0 ? ` · dust ${p.dust}` : ""}${typeof p.ozone === "number" ? `<br/>Ozone ${p.ozone} µg/m³` : ""}`
    + `${typeof p.nitrogen_dioxide === "number" ? ` · NO₂ ${p.nitrogen_dioxide}` : ""}<br/><span class="muted">Open-Meteo (CAMS forecast) for ${esc(p.time)} UTC</span>`;
  if (layer === "forecast_skill") return `<b>${esc(p.name)}</b>${p.airport ? ` <span class="muted">(${esc(p.airport)})</span>` : ""}<br/>`
    + (p.best ? `Most right lately: <b>${esc(p.best_name)}</b>${typeof p.temp === "number" ? `, about ${p.temp.toFixed(1)}° off` : ""}`
      + `${p.runner_up ? `<br/>Next best: ${esc(p.runner_up)}` : ""}<br/><span class="muted">${num(p.n)} forecasts checked over ${esc(p.days)} days`
      + `${typeof p.airport_share === "number" ? `, ${Math.round(p.airport_share * 100)}% against airport reports` : ""}</span>`
      : `Not enough forecasts checked yet (${esc(p.days)} days in)`)
    + `<br/><a href="/climate?tab=skill">Forecast accuracy</a>`;
  if (layer === "coral_alerts") return `<b>${esc(p.name)}</b><br/>Coral bleaching: ${esc(p.label)} (highest in the last 7 days)`;
  if (layer === "nz_wastewater") return `<b>${esc(p.name)}</b>${p.region ? `, ${esc(p.region)}` : ""}<br/>${num(p.value)} virus copies per person per day, week to ${esc(p.week)}`
    + `${typeof p.change === "number" ? `<br/>${p.change > 0 ? "+" : ""}${p.change}% on the month before` : ""}${typeof p.population === "number" ? `<br/>Serves ${num(p.population)} people` : ""}`
    + `${p.recent ? "" : "<br/><span class=\"muted\">No recent samples</span>"}`;
  if (layer === "power_plants") return `<b>${esc(p.name)}</b><br/>${esc(p.fuel)}${typeof p.mw === "number" ? `, ${num(p.mw)} MW` : ""}`
    + `${p.year ? ` · built ${esc(p.year)}` : ""}${p.owner ? `<br/>${esc(p.owner)}` : ""}`;
  if (layer === "power_sites") return `<b>${esc(p.name)}</b><br/>${esc(p.fuel === "Other" ? "Power plant (kind not given)" : `${p.fuel} power plant`)}`
    + `${typeof p.mw === "number" ? `, ${num(p.mw, 1)} MW` : ""}<br/>${num(p.ha, 1)} ha of ground${p.operator ? `<br/>${esc(p.operator)}` : ""}`;
  if (layer === "power_links") return `<b>${esc(p.from_name)} → ${esc(p.to_name)}</b>, ${esc(p.year)}<br/>${num(p.sent)} GWh sent, `
    + `${num(p.back)} GWh back<br/>Net ${num(p.net)} GWh to ${esc(p.to_name)}`;
  if (layer === "timezones") return zoneText(String(p.tz ?? p.name ?? ""), esc);
  if (layer === "railways") return `<b>Railway</b>${p.rank === 1 ? " (main line)" : ""}`;
  if (layer === "rail_freight") {
    if (p.rank === 3) return "<b>Freight trains</b><br/>Fewer than 10 in the year (the count is not given)<br/><span class=\"muted\">Dec 2022 to Nov 2023, ARTC network</span>";
    let raw: unknown = p.kinds;  // MapLibre hands nested objects back as JSON text
    if (typeof raw === "string") { try { raw = JSON.parse(raw); } catch { raw = null; } }
    const kinds = raw && typeof raw === "object" ? Object.entries(raw as Record<string, number>).sort((a, b) => b[1] - a[1]) : [];
    return `<b>Freight trains</b><br/>${num(p.trains)} in the year, about ${num(p.per_week, 1)} a week`
      + `${typeof p.tonnes === "number" ? `<br/>${num(p.tonnes / 1e6, 1)} million gross tonnes` : ""}`
      + `${kinds.length ? `<br/>${kinds.map(([k, v]) => `${esc(k === "Intermodal+Steel" ? "Containers and steel" : k)} ${num(v)}`).join(", ")}` : ""}`
      + `${typeof p.speed === "number" ? `<br/>Average speed ${num(p.speed, 1)} km/h` : ""}`
      + "<br/><span class=\"muted\">Dec 2022 to Nov 2023, ARTC network</span>";
  }
  if (layer === "power_lines") return `<b>Power line</b>${p.rank === 1 ? " (mapped)" : " (predicted)"}${p.kv ? `<br/>${esc(p.kv)} kV` : ""}`;
  if (layer === "storms_active") {
    const cat = typeof p.cat === "number" ? (p.cat > 0 ? `category ${p.cat}` : "tropical storm") : "";
    return `<b>${esc(p.name)}</b> (active)<br/>${esc(p.basin)} · strongest so far: ${cat}${typeof p.wind === "number" ? ` (${p.wind} knots)` : ""}`
      + (p.last ? `<br/>Last position ${esc(p.last)} UTC` : "");
  }
  if (layer === "transit_lines") return `<b>${esc(p.name)}</b> (line)`;
  if (layer === "tide_gauges") {
    const t = (v: unknown) => (typeof v === "number" ? `${v > 0 ? "+" : ""}${v.toFixed(1)} mm a year` : "not enough years");
    return `<b>${esc(p.name)}</b> (tide gauge)<br/>${esc(p.from)}-${esc(p.to)}: ${t(p.trend)}<br/>Last 30 years: ${t(p.trend30)}`;
  }
  if (layer === "hospitals") {
    const kind = p.tier === "clinic" ? "likely a clinic or health post" : p.tier === "unsure" ? "hospital or clinic, not sure" : "hospital";
    return `<b>${esc(p.name)}</b> (${kind})${typeof p.beds === "number" ? `<br/>${p.beds.toLocaleString()} beds` : "<br/>Beds not given"}`
      + (p.kind ? `<br/>${esc(p.kind)}` : "")
      + (p.found ? `<br/><span class="small">Listed by ${esc(p.found)}</span>` : "");
  }
  if (layer === "military_bases") {
    return `<b>${esc(p.name)}</b> (${esc(p.type ?? "military base")})${p.operator ? `<br/>Run by ${esc(p.operator)}` : ""}`;
  }
  if (layer === "transit_stations") return `<b>${esc(p.name)}</b> (station)${p.system ? `<br/>${esc(p.system)}` : ""}`;
  if (layer === "universities") {
    return `<b>${esc(p.name)}</b> (university)${typeof p.students === "number" ? `<br/>${Math.round(p.students).toLocaleString()} students` : ""}`;
  }
  if (layer === "companies") {
    const rev = typeof p.revenue === "number" ? `<br/>Revenue ${esc(p.currency)} ${(p.revenue / 1e9).toFixed(1)} billion${p.revenue_year ? ` (${p.revenue_year})` : ""}` : "";
    return `<b>${esc(p.name)}</b> (company)${rev}${p.industry ? `<br/>${esc(p.industry)}` : ""}`;
  }
  if (layer === "antarctic_stations") {
    return `<b>${esc(p.name)}</b> (research station)${p.operator ? `<br/>${esc(p.operator)}` : ""}${p.country ? ` · ${esc(p.country)}` : ""}`
      + (p.opened ? `<br/>Opened ${esc(p.opened)}` : "");
  }
  if (layer === "antarctic_claims") return `<b>${esc(p.name)}</b>${p.overlap ? "<br/>Overlaps another claim" : ""}`;
  if (layer === "points") {
    return `<b>${esc(p.name)}</b>${p.capital ? " (capital)" : ""}${p.text ? `<br/>${esc(p.text)}` : ""}`;
  }
  if (layer === "active_faults") {
    return `<b>${esc(p.name)}</b> (fault)${p.slip ? `<br/>${esc(p.slip)}` : ""}${typeof p.rate === "number" ? ` · ${p.rate} mm a year` : ""}`;
  }
  return `<b>${esc(p.name)}</b>${p.type ? `<br/>${esc(p.type)}` : ""}`;
}

const compass = (deg: number) => ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"][Math.round(((deg % 360) + 360) % 360 / 45) % 8];

// The card a click on a "here" feature opens: a few lines about it and links to look closer.
export function hereCard(layer: string, p: Record<string, unknown>, at: { lng: number; lat: number }):
  { title: string; lines: string[]; links: { label: string; href: string; hint: string }[];
    image?: { src: string; big?: string; href?: string; caption?: string }; radio?: { id: string; name: string; stream: string; hls?: boolean; homepage?: string | null; codec?: string | null; bitrate?: number | null } } {
  if (layer === "land_cessions") {
    const links = (Array.isArray(p.links) ? (p.links as string[]) : []).filter((u) => /^https?:/.test(u));
    return { title: String(p.tribes || "Land handed over"),
      lines: [`Signed away ${p.date || p.year}${Number(p.dates) > 1 ? ` (first of ${p.dates} dates for this piece)` : ""}`,
        p.states ? `Now in ${p.states}` : "", typeof p.km2 === "number" ? `${num(p.km2)} km²` : "",
        p.today ? `Nations today: ${p.today}` : "", `Royce cession number ${p.num}`,
        "From the US Forest Service map of tribal lands ceded to the United States (Royce, 1899). Many were signed under pressure or never honoured."].filter(Boolean),
      links: [
        ...(p.treaty && /^https?:/.test(String(p.treaty)) ? [{ label: "The treaty (Kappler)", hint: "Full text of the treaty", href: String(p.treaty) }] : []),
        ...(p.royce && /^https?:/.test(String(p.royce)) ? [{ label: "Royce's map and schedule", hint: "Library of Congress scan", href: String(p.royce) }] : []),
        ...links.filter((u) => u !== p.treaty && u !== p.royce).slice(0, 2).map((u) => ({ label: "More about this cession", hint: u, href: u })),
        { label: "First peoples of North America", hint: "The story, with land handed over by decade", href: "/stories/first-peoples" }] };
  }
  if (layer === "native_territories" || layer === "native_languages" || layer === "native_treaties") {
    const what = layer === "native_territories" ? "Territory" : layer === "native_languages" ? "Language area" : "Treaty area";
    const dir = layer === "native_territories" ? "territories" : layer === "native_languages" ? "languages" : "treaties";
    return { title: String(p.name ?? what),
      lines: [`${what} drawn by Native Land Digital${typeof p.km2 === "number" ? `, about ${num(p.km2)} km²` : ""}.`,
        "These maps are not legal or official boundaries; nations' own views of their lands differ and overlap."],
      links: [{ label: "On native-land.ca", hint: "Their page, with sources and links to the nation", href: String(p.url || (p.slug ? `https://native-land.ca/maps/${dir}/${p.slug}` : "")) }].filter((l) => /^https?:/.test(l.href)) };
  }
  if (layer === "dplace_societies") {
    return { title: String(p.name ?? "Society"),
      lines: [p.food_words ? `Food: ${p.food_words}` : "", p.settled ? `Settlement: ${p.settled}` : "", p.biggest ? `Biggest communities: ${p.biggest}` : "",
        p.levels ? `Levels of rule above the local community: ${p.levels}` : "", p.year ? `As described about ${p.year}${p.region ? `, ${p.region}` : ""}` : "",
        "From the Ethnographic Atlas in D-PLACE (CC BY): how anthropologists recorded each society, mostly 1850-1950."].filter(Boolean),
      links: p.id ? [{ label: "On D-PLACE", hint: "All the coded facts, with sources", href: `https://d-place.org/society/${encodeURIComponent(String(p.id))}` }] : [] };
  }
  if (layer === "native_lands") {
    return { title: String(p.name ?? "Native land"),
      lines: [`${NATIVE_LAND_KIND[String(p.kind)] ?? p.kind ?? ""}${p.country === "CAN" ? " (Canada)" : " (United States)"}${typeof p.km2 === "number" ? `, ${num(p.km2)} km²` : ""}`,
        typeof p.people === "number" ? `${num(p.people)} people live here (2020 census)` : "",
        typeof p.native_share === "number" ? `${p.native_share}% Native American or Alaska Native` : "",
        typeof p.income === "number" ? `Median household income $${num(p.income)}` : "", typeof p.poverty === "number" ? `${p.poverty}% below the poverty line` : ""].filter(Boolean),
      links: [
        ...(p.url && /^https?:/.test(String(p.url)) ? [{ label: "Government page", hint: "Indigenous Services Canada", href: String(p.url) }] : []),
        { label: "First peoples card", hint: "Population, shares and land over time", href: `/entity/${p.country === "CAN" ? "CAN" : "USA"}` }] };
  }
  if (layer === "street_photos") {
    const when = p.taken ? dayText(String(p.taken)) : "";
    return { title: `Street photo${when ? `, ${when}` : ""}`,
      lines: [typeof p.facing === "number" ? `Facing ${compass(p.facing)} (${Math.round(p.facing)}°)` : "", `${p.source}${p.by ? `, by ${p.by}` : ""}${p.licence ? ` (${p.licence})` : ""}`].filter(Boolean),
      image: p.picture || p.thumb ? { src: String(p.picture || p.thumb), big: p.big ? String(p.big) : undefined, href: String(p.page || p.picture), caption: "Click the picture to open it on the photo site, where you can step along the street." } : undefined,
      links: [{ label: `Open on ${p.source}`, hint: "The photo site: full size, and the next photos along the street", href: String(p.page ?? "") }].filter((l) => l.href) };
  }
  if (layer === "wildlife") {
    const seen = p.seen ? timeText(String(p.seen), { year: false, weekday: true }) : "";
    return { title: String(p.name ?? "Sighting"),
      lines: [p.latin && p.latin !== p.name ? String(p.latin) : "", `${p.group_label}${seen ? `, seen ${seen}` : ""}${p.place ? ` near ${p.place}` : ""}`,
        `${p.grade === "research" ? "Research grade (identified by others too)" : "Needs ID (not yet confirmed by others)"}${p.by ? `; by ${p.by}` : ""}${p.licence ? ` (${String(p.licence).toUpperCase()})` : ""}`,
        p.obscured ? "Its spot is blurred by iNaturalist, as for rare or threatened species." : ""].filter(Boolean),
      image: p.picture ? { src: String(p.picture), href: String(p.page ?? p.picture) } : undefined,
      links: [{ label: "The sighting on iNaturalist", hint: "Photos, who identified it and where", href: String(p.page ?? "") }].filter((l) => l.href) };
  }
  if (layer === "radar_ships") {
    const when = timeText(utc(String(p.when ?? "")));
    const why = String(p.reasons ?? "").split(" · ").filter(Boolean);
    return { title: p.matched ? "Ship seen by radar (it had AIS)" : `Possible dark ship (${p.confidence} confidence)`,
      lines: [`${p.kind === "optical" ? "Sentinel-2 optical" : "Sentinel-1 radar"} picture, ${when}${typeof p.length_m === "number" ? `; about ${Math.round(p.length_m)} m long` : ""}${typeof p.speed_kn === "number" ? `, about ${Math.round(p.speed_kn)} knots` : ""}`,
        ...why, p.matched ? "" : "A spot with no AIS is not proof of anything: AIS is not required for every boat, receivers miss some, and the picture model makes mistakes. Mark it on the Satellite page if you check it."].filter(Boolean),
      links: [{ label: "Dark ships on the Satellite page", hint: "This area's spots, with Looks right / Wrong", href: `/spotting?tab=darkships&lon=${at.lng.toFixed(3)}&lat=${at.lat.toFixed(3)}` },
        { label: "Before and after pictures here", hint: "Sentinel pictures round that day", href: `/spotting?tab=events&lon=${at.lng.toFixed(4)}&lat=${at.lat.toFixed(4)}&day=${String(p.when ?? "").slice(0, 10)}` },
        { label: "Global Fishing Watch map here", hint: "Their own map with the same spots", href: `https://globalfishingwatch.org/map/?latitude=${at.lat.toFixed(3)}&longitude=${at.lng.toFixed(3)}&zoom=9` }] };
  }
  if (layer === "went_dark") {
    return { title: `${p.name || `Ship ${p.mmsi}`}: silent ${p.silent_hours} hours (${p.confidence} confidence)`,
      lines: [`Last heard ${String(p.last_heard).replace("T", " ")} UTC${p.heard_again ? `; heard again ${String(p.heard_again).replace("T", " ")} UTC, ${p.jump_km} km away` : "; not heard again yet"}`,
        ...String(p.reasons ?? "").split(" · ").filter(Boolean),
        "Ships often fall silent because no receiver hears them, or AIS is switched off for safety in some waters; this is a reason to look, not a finding."],
      links: [{ label: "The ship's card", hint: "Its details and past track", href: `/live?tab=ships&id=${encodeURIComponent(String(p.mmsi ?? ""))}` },
        { label: "Radar spots round then", hint: "Satellite > Dark ships for this area", href: `/spotting?tab=darkships&lon=${at.lng.toFixed(3)}&lat=${at.lat.toFixed(3)}` }] };
  }
  if (layer === "oil_slicks") {
    return { title: `Possible oil slick (${p.confidence} confidence)`,
      lines: [`Seen ${String(p.when).replace("T", " ")} UTC in a Sentinel-1 radar picture; ${p.area_km2} km², ${p.length_km} km long`,
        ...String(p.reasons ?? "").split(" · ").filter(Boolean), "Calm water, algae and rain can also show dark in radar."],
      links: [{ label: "This slick on Cerulean", hint: "SkyTruth's page: the radar picture and the ships or rigs most likely behind it", href: String(p.page ?? "") }].filter((l) => l.href) };
  }
  if (layer === "building_changes") {
    const z = 16;
    return { title: `${p.label} (${p.confidence} confidence)`,
      lines: [`About ${p.ha} ha, first in the ${p.year} map and in every map since (${p.years_held} years)${p.was ? `; before, the map said ${p.was}` : ""}`,
        String(p.reasons ?? ""), "From Esri's yearly 10 m land cover maps, which see estates and blocks, not single houses, and flicker from year to year: check the pictures before trusting it."].filter(Boolean),
      links: [{ label: "Then and now pictures", hint: "Slide between years of satellite (and in NZ, aerial) pictures", href: `/spotting?tab=thennow&lon=${at.lng.toFixed(5)}&lat=${at.lat.toFixed(5)}&z=${z}` },
        { label: "Buildings and land here", hint: "The list with Looks right / Wrong", href: `/spotting?tab=land&lon=${at.lng.toFixed(4)}&lat=${at.lat.toFixed(4)}` }] };
  }
  if (layer === "shipyards") {
    return { title: String(p.name ?? "Shipyard"),
      lines: [[p.country, p.owner, p.builds].filter(Boolean).join(" · "), typeof p.ha === "number" ? `About ${num(p.ha, 0)} ha` : "",
        typeof p.hulls === "number" ? `${p.hulls} hulls afloat at the radar check of ${p.day}${p.new ? `, ${p.new} possibly new` : ""}${p.gone ? `, ${p.gone} possibly gone` : ""}` : "Not checked from radar yet",
        p.ships ? `${p.ships} new ships first heard here` : ""].filter(Boolean),
      links: [{ label: "The yard's card", hint: "Radar pictures, hull counts, possible launches and deliveries", href: `/spotting?tab=shipyards&yard=${encodeURIComponent(String(p.id ?? ""))}` },
        { label: "Who builds the world's ships", hint: "Sectors > Shipyards", href: "/sectors?tab=shipyards" },
        { label: "Then and now pictures", hint: "Slide between years of pictures here", href: `/spotting?tab=thennow&lon=${at.lng.toFixed(5)}&lat=${at.lat.toFixed(5)}&z=14` }] };
  }
  if (layer === "projects_building") {
    return { title: String(p.name ?? "Project"),
      lines: [`${STAGE_WORDS[String(p.stage)] ?? p.stage}${p.life === "history" ? ", finished and kept as history" : p.life === "review" ? ", in review" : ""}`,
        typeof p.size === "number" ? `${num(p.size, 0)} ${p.unit ?? ""}` : "", p.country ? String(p.country) : "", p.added ? `Watched since ${dayText(String(p.added))}` : ""].filter(Boolean),
      links: [{ label: "The project's card", hint: "Start and end pictures, stages and checks", href: `/spotting?tab=projects&project=${encodeURIComponent(String(p.id ?? ""))}` },
        { label: "Then and now pictures", hint: "Slide between years of pictures here", href: `/spotting?tab=thennow&lon=${at.lng.toFixed(5)}&lat=${at.lat.toFixed(5)}&z=15` }] };
  }
  if (layer === "lidar_coverage") {
    return { title: String(p.title ?? "Laser survey"),
      lines: [`Flown ${p.years ?? "?"}${p.trees ? ": bare ground and the top of the trees and buildings" : ": bare ground only"}`, p.who ? `Paid for by ${p.who}` : "",
        "Other surveys may cover this spot too: the link lists them all."].filter(Boolean),
      links: [{ label: "Laser surveys here", hint: "Every survey here, and a button to watch a 5 km zone with its laser card", href: `/spotting?tab=lidar&lon=${at.lng.toFixed(5)}&lat=${at.lat.toFixed(5)}` }] };
  }
  if (layer === "my_zones") {
    const state = { changed: "Something changed at the last check", same: "No change at the last check", cloudy: "Too cloudy at the last check", new: "Not checked yet" }[String(p.state)] ?? "";
    return { title: String(p.name ?? "Zone"),
      lines: [state, String(p.summary ?? ""), p.day ? `Last check ${p.day}${p.confidence ? ` (${p.confidence} confidence)` : ""}` : "", typeof p.km2 === "number" ? `${num(p.km2, 1)} km²` : ""].filter(Boolean),
      image: p.picture ? { src: String(p.picture), caption: "The newest clear picture from the last check" } : undefined,
      links: [{ label: "The zone's reports", hint: "Satellite > Things I watch > My zones", href: `/spotting?tab=zones&zone=${encodeURIComponent(String(p.id ?? ""))}` },
        { label: "Then and now pictures", hint: "Slide between years of pictures here", href: `/spotting?tab=thennow&lon=${at.lng.toFixed(5)}&lat=${at.lat.toFixed(5)}&z=13` }] };
  }
  if (layer === "maxar_pictures") {
    const lon = typeof p.lon === "number" ? p.lon : at.lng, lat = typeof p.lat === "number" ? p.lat : at.lat;
    return { title: String(p.title ?? "Sharp pictures"),
      lines: [`${p.pictures ?? "Some"} ${p.who ?? "Maxar"} pictures${p.last ? `, ${p.first && p.first !== p.last ? `${p.first} to ` : ""}${p.last}` : ""}`,
        p.new ? `New: first seen ${p.first_seen}` : "", "Pictures released free after disasters (CC BY-NC 4.0): Maxar and Vantor 30-50 cm, Planet about 50 cm to 4 m."].filter(Boolean),
      links: [{ label: "Look in Then and now", hint: "They are in the picture list there", href: `/spotting?tab=thennow&lon=${Number(lon).toFixed(5)}&lat=${Number(lat).toFixed(5)}&z=14` }] };
  }
  if (layer === "big_events") {
    return { title: String(p.name ?? "Event"),
      lines: [`${p.kind_name ?? "Event"}${typeof p.mag === "number" ? `, magnitude ${Number(p.mag).toFixed(1)}` : ""}${p.time ? `, ${timeText(utc(String(p.time)))}` : ""}`,
        p.live ? "Still being checked" : "Closed: checks finished",
        typeof p.deaths_likely === "string" && p.deaths_likely ? `Deaths likely: ${p.deaths_likely}` : "",
        `${p.news ?? 0} news stories, ${p.pictures ?? 0} pictures saved${Number(p.new) > 0 ? `; ${p.new} changes you have not looked at` : ""}`].filter(Boolean),
      links: [{ label: "Event screen", hint: "The event, news, before and after pictures and the checks", href: `/event?id=${encodeURIComponent(String(p.id ?? ""))}` },
        { label: "All big events", hint: "Events > Big events", href: "/events?tab=big" }] };
  }
  if (layer === "watched_fields") {
    return { title: String(p.name ?? "Field"),
      lines: [p.flag ? `${p.flag} (${p.confidence} confidence)` : "Nothing flagged", typeof p.ndvi === "number" ? `Greenness ${Number(p.ndvi).toFixed(2)} in the last clear picture (${p.last})` : "No clear picture yet",
        `${p.ha} ha`].filter(Boolean),
      links: [{ label: "The field's greenness line", hint: "Satellite > My fields", href: `/spotting?tab=fields&field=${encodeURIComponent(String(p.id ?? ""))}` }] };
  }
  if (layer === "gas_flares") {
    const now = Number(p.bcm), before = typeof p.bcm_before === "number" ? Number(p.bcm_before) : null;
    const change = before && before > 0 ? Math.round((now / before - 1) * 100) : null;
    return { title: `Gas flare${p.country ? `, ${p.country}` : ""}`,
      lines: [`${(now * 1000).toFixed(0)} million m³ of gas burnt off in ${p.year}${change !== null ? ` (${change > 0 ? "+" : ""}${change}% on the year before)` : ""}`,
        p.first_year ? `Seen burning since ${p.first_year}` : "", p.kind && p.kind !== "Not given" ? `Kind: ${p.kind}` : "",
        "Measured from VIIRS satellite night-time heat (World Bank Global Gas Flaring Tracker). Flaring is gas the site could not use or sell."].filter(Boolean),
      links: [{ label: "Is it burning now?", hint: "Satellite > Plants running (fire spots in the last days)", href: `/spotting?tab=extract&lon=${at.lng.toFixed(4)}&lat=${at.lat.toFixed(4)}` },
        { label: "Then and now pictures", hint: "See the site", href: `/spotting?tab=thennow&lon=${at.lng.toFixed(5)}&lat=${at.lat.toFixed(5)}&z=15` }] };
  }
  if (layer === "mines") {
    const box = Array.isArray(p.box) ? (p.box as number[]) : typeof p.box === "string" ? (JSON.parse(String(p.box)) as number[]) : null;
    return { title: `Mine${p.country ? `, ${p.country}` : ""}`,
      lines: [`${Number(p.ha).toLocaleString()} ha outlined from satellite pictures of about 2019 (pits, waste heaps, tailings, plants)`,
        "What is mined is not in the outlines. Mine activity on the Satellite page shows whether its bare ground is growing."],
      links: [{ label: "Is it growing?", hint: "Satellite > Mine activity", href: `/spotting?tab=extract&lon=${at.lng.toFixed(4)}&lat=${at.lat.toFixed(4)}` },
        { label: "Then and now pictures", hint: "See it over the years", href: `/spotting?tab=thennow&lon=${at.lng.toFixed(5)}&lat=${at.lat.toFixed(5)}&z=${box && box[2] - box[0] > 0.05 ? 13 : 15}` }] };
  }
  if (layer === "big_mines") {
    const unit = metalUnit(p.metal as string);
    const also = String(p.also ?? "").split(",").filter(Boolean).map((m) => metalName(m).toLowerCase());
    return { title: `${p.name}${p.country ? `, ${p.country}` : ""}`,
      lines: [`${metalName(p.metal as string)} mine${also.length ? `, also ${also.join(", ")}` : ""}${p.kind ? ` (${String(p.kind).toLowerCase()})` : ""}`,
        typeof p.output === "number" ? `Output: ${tonnes(p.output, unit)} in ${p.year}${typeof p.rank === "number" ? `, #${p.rank} of the ${metalName(p.metal as string).toLowerCase()} mines on the map` : ""}` : "No output figure",
        p.owners ? `Owned by ${p.owners}` : "", p.operator && p.operator !== p.owners ? `Run by ${p.operator}` : "",
        p.opened ? `Opened ${p.opened}${typeof p.years === "number" ? `: ${p.years} years ${p.closed || p.status === "closed" ? "of mining" : "so far"}` : ""}${p.closed ? `, closed ${p.closed}` : ""}` : "Opening year not known",
        p.status && p.status !== "operating" ? `Status: ${STATUS_WORDS[String(p.status)] ?? p.status}` : "",
        p.note ? String(p.note) : "", `Listed by ${p.found}`].filter(Boolean),
      links: [{ label: "Biggest mines of this metal", hint: "Sectors > Mines", href: `/sectors?tab=mines&metal=${encodeURIComponent(String(p.metal ?? ""))}` },
        ...(p.wiki ? [{ label: "Wikipedia", hint: "Its article", href: String(p.wiki) }] : []),
        { label: "Then and now pictures", hint: "See the pit over the years", href: `/spotting?tab=thennow&lon=${at.lng.toFixed(5)}&lat=${at.lat.toFixed(5)}&z=13` }] };
  }
  if (layer === "big_fields") {
    return { title: `${p.name}${p.country ? `, ${p.country}` : ""}`,
      lines: [`${fieldKindName(p.kind as string)} field${p.setting ? `, ${p.setting}` : ""}${p.basin ? " (a whole basin or play, not one field)" : ""}`,
        typeof p.boe_kbd === "number" ? `Output: ${fieldOutput(p)} in ${p.year}${p.forecast ? " (expected)" : ""}, ${boe(Number(p.boe_kbd))} all told${typeof p.rank === "number" ? `, #${p.rank} on the map` : ""}` : "No output figure",
        typeof p.reserves_mboe === "number" ? `Reserves left: ${mboe(Number(p.reserves_mboe))}${p.reserves_year ? ` (${p.reserves_year})` : ""}${typeof p.years_left === "number" ? `, about ${p.years_left} years at today's rate` : ""}` : "",
        p.operator ? `Run by ${p.operator}` : "", p.owners && p.owners !== p.operator ? `Owned by ${p.owners}` : "",
        p.status && p.status !== "producing" ? `Status: ${FIELD_STATUS_WORDS[String(p.status)] ?? p.status}` : "",
        p.note ? String(p.note) : "", p.found_by ? `Listed by ${p.found_by}` : ""].filter(Boolean),
      links: [{ label: "Biggest fields", hint: "Sectors > Fields", href: `/sectors?tab=fields${p.kind === "gas" ? "&kind=gas" : p.kind === "oil" ? "&kind=oil" : ""}` },
        ...(p.page ? [{ label: "Official page", hint: "The regulator's or ministry's page", href: String(p.page) }] : []),
        ...(p.wiki ? [{ label: "Wikipedia", hint: "Its article", href: String(p.wiki) }] : []),
        { label: "Gas flares near it", hint: "Satellite > Plants running", href: `/spotting?tab=extract&lon=${at.lng.toFixed(4)}&lat=${at.lat.toFixed(4)}` }] };
  }
  if (layer === "renewables") {
    const wind = p.kind === "wind";
    return { title: wind ? `${p.turbines} wind turbine${p.turbines === 1 ? "" : "s"} within about 5 km` : `Solar farm, ${p.ha} ha`,
      lines: [wind ? `First seen ${p.first_year}${p.year !== p.first_year ? `, newest ${p.year}` : ""}` : `First seen ${p.year}${p.quarter ? ` (quarter ${p.quarter})` : ""}${p.year === 2017 ? ", so built then or before" : ""}`,
        p.was ? `The land in 2018: ${p.was}` : "", p.country ? String(p.country) : "",
        "Found by a model in Planet's quarterly satellite mosaics (Global Renewables Watch, to mid 2024); a few may be other things."].filter(Boolean),
      links: [{ label: "Then and now pictures", hint: "See it being built", href: `/spotting?tab=thennow&lon=${at.lng.toFixed(5)}&lat=${at.lat.toFixed(5)}&z=${wind ? 14 : 16}` }] };
  }
  if (layer === "disaster_events") {
    const ems = p.source === "ems";
    return { title: String(p.label ?? "Event"),
      lines: [`${p.kind ?? ""}${p.when ? `, ${dayText(String(p.when).slice(0, 10))}` : ""}${p.country ? `, ${p.country}` : ""}`, ems ? "Copernicus EMS mapped it from satellite pictures." : `GDACS ${p.alert ?? ""} alert.`].filter(Boolean),
      links: [{ label: "Before and after pictures", hint: "Satellite > Disasters and events", href: `/spotting?tab=events&event=${encodeURIComponent(String(p.id ?? ""))}&lon=${at.lng.toFixed(4)}&lat=${at.lat.toFixed(4)}&day=${String(p.when ?? "").slice(0, 10)}` },
        ...(p.page ? [{ label: ems ? "On Copernicus EMS" : "On GDACS", hint: "Their own page", href: String(p.page) }] : [])] };
  }
  if (layer === "radio") {
    return { title: String(p.name ?? "Radio station"),
      lines: [[p.place, p.country].filter(Boolean).join(", "), p.tags ? String(p.tags).split(",").slice(0, 6).join(", ") : "", p.language ? `In ${p.language}` : ""].filter(Boolean),
      radio: p.stream ? { id: String(p.id), name: String(p.name ?? ""), stream: String(p.stream), hls: !!p.hls, homepage: p.homepage ? String(p.homepage) : null,
        codec: p.codec ? String(p.codec) : null, bitrate: typeof p.bitrate === "number" ? p.bitrate : null } : undefined,
      links: [...(p.homepage ? [{ label: "The station's website", hint: "Its own page", href: String(p.homepage) }] : []),
        { label: "On Radio Browser", hint: "The open directory the list comes from", href: `https://www.radio-browser.info/history/${encodeURIComponent(String(p.id ?? ""))}` }] };
  }
  if (layer === "satellites") {
    return { title: String(p.name ?? "Satellite"),
      lines: [`${p.group_label}`, typeof p.height_km === "number" ? `${num(p.height_km)} km up, ${p.speed_kms} km a second, once round the Earth every ${p.period_min} minutes` : "",
        p.inclination ? `Orbit tilted ${Number(p.inclination).toFixed(1)}° to the equator` : "", p.launched ? `Launched ${String(p.launched).slice(0, 4)} (${p.launched})` : "",
        p.sunlit ? "In sunlight now" : "In Earth's shadow now"].filter(Boolean),
      links: [{ label: "Its orbit on CelesTrak", hint: "Orbit elements and more", href: `https://celestrak.org/satcat/table-satcat.php?CATNR=${encodeURIComponent(String(p.id ?? ""))}` },
        { label: "Passes over Auckland and elsewhere", hint: "Solar system > Space stations overhead", href: "/space?view=passes" }] };
  }
  if (layer === "gps_jamming") {
    const week = String(p.week ?? "").split(",");
    const start = new Date(`${p.day}T00:00:00Z`).getTime() - 6 * 86_400_000;
    return { title: `${p.pct}% of planes with poor GPS accuracy`,
      lines: [`${p.poor} of ${p.planes} different planes on ${dayText(String(p.day))} (UTC day) reported poor position accuracy (NACp below 8, or NIC below 7).`,
        `Last 7 days: ${week.map((v, i) => `${new Date(start + i * 86_400_000).toLocaleDateString(undefined, { weekday: "short", timeZone: "UTC" })} ${v === "" ? "–" : `${v}%`}`).join(" · ")}`,
        "Many planes at once usually means jamming or spoofing nearby; a few can be old equipment or planes far from a receiver. Counted from adsb.lol's volunteer receivers every half hour, the way gpsjam.org does it."],
      links: [{ label: "gpsjam.org for this area", hint: "The same method with every plane, a day behind", href: `https://gpsjam.org/?lat=${at.lat.toFixed(2)}&lon=${at.lng.toFixed(2)}&z=6` },
        ...lookCloser(at.lat, at.lng).slice(0, 1)] };
  }
  if (layer === "weather_warnings") {
    const when = (v: unknown) => (typeof v === "number" ? timeText(v * 1000, { year: false, weekday: true }) : "");
    return { title: String(p.headline || p.event || "Weather warning"),
      lines: [`${p.severity ?? "Unknown"} severity${p.colour_name ? ` (${p.colour_name})` : ""}${p.urgency ? `, ${String(p.urgency).toLowerCase()}` : ""}${p.certainty ? `, ${String(p.certainty).toLowerCase()}` : ""}`,
        p.area ? `Where: ${p.area}` : "", p.onset || p.expires ? `When: ${when(p.onset)}${p.expires ? ` to ${when(p.expires)}` : ""}` : "",
        p.description ? String(p.description) : "", p.instruction ? String(p.instruction) : "",
        `Issued by ${p.sender || p.source}${p.source && p.sender ? ` (via ${p.source})` : ""}`].filter(Boolean),
      links: [...(p.url ? [{ label: "The warning in full", hint: "From the weather service", href: String(p.url) }] : []), ...lookCloser(at.lat, at.lng).slice(0, 1)] };
  }
  if (layer === "live_military") {
    const hex = String(p.id ?? "");
    return { title: String(p.callsign || hex || "Military plane"),
      lines: [p.type ? `Type ${p.type}` : "", typeof p.altitude_m === "number" ? `${num(p.altitude_m)} m up` : "",
        typeof p.speed_kmh === "number" ? `${p.speed_kmh} km/h` : "", "Seen by adsb.lol's volunteer receivers. Many military flights switch their transponder off, so this is never the whole picture."].filter(Boolean),
      links: [{ label: "Follow it on adsb.lol", hint: "The plane's track on the volunteer map", href: `https://globe.adsb.lol/?icao=${encodeURIComponent(hex)}` },
        ...lookCloser(at.lat, at.lng).slice(0, 1)] };
  }
  if (layer === "live_trains") {
    const late = typeof p.delay_min === "number" ? (p.delay_min <= 0 ? "On time" : `${num(p.delay_min, 1)} minutes late`) : "Lateness not given by the feed";
    let cars: { n: number; label?: string | null; occupancy?: string | null; quiet?: boolean }[] = [];
    try { cars = typeof p.carriages === "string" ? JSON.parse(p.carriages) : Array.isArray(p.carriages) ? p.carriages as typeof cars : []; } catch { cars = []; }
    const full = p.occupancy ? `How full: ${OCCUPANCY_LABEL[String(p.occupancy)] ?? p.occupancy}` : "";
    const byCar = cars.length ? `${cars.length} carriages${cars.some((c) => c.occupancy) ? `: ${cars.map((c) => `${c.n} ${OCCUPANCY_SHORT[String(c.occupancy)] ?? "?"}${c.quiet ? " (quiet)" : ""}`).join(", ")}` : ""}` : "";
    return { title: String(p.line || p.label || "Train"),
      lines: [late, full, byCar, p.network ? `Network: ${p.network}` : "", p.label && p.label !== p.line ? `Train ${p.label}` : "", typeof p.speed_kmh === "number" ? `${num(p.speed_kmh)} km/h` : "", "Its path over the last two hours is drawn on the map."].filter(Boolean),
      links: [{ label: "Lateness by line", hint: "Transport > Congestion, trains", href: `/transport?tab=congestion&part=trains&feed=${encodeURIComponent(String(p.id ?? "").split(":")[0])}` }] };
  }
  if (layer === "count_sites") {
    return { title: String(p.name ?? "Counting site"),
      lines: [typeof p.vehicles === "number" ? `${num(p.vehicles)} vehicles a day last week` : "",
        typeof p.vs_normal === "number" ? `${p.vs_normal > 0 ? "+" : ""}${num(p.vs_normal)}% against the eight weeks before` : "",
        p.source_name ? `Source: ${p.source_name}` : ""].filter(Boolean),
      links: [{ label: "Hours and days", hint: "Transport > Congestion, this site", href: `/transport?tab=congestion&part=roads&site=${encodeURIComponent(String(p.id ?? ""))}` }] };
  }
  if (layer === "airport_busy") {
    return { title: `${p.name ?? p.icao} (${p.icao})`,
      lines: [typeof p.per_day === "number" ? `${num(p.per_day)} flights a day (last four weeks)` : "",
        typeof p.peak_flights === "number" ? `Busiest weekday hour: ${num(p.peak_flights)} flights${p.peak_hour != null ? ` at ${String(p.peak_hour).padStart(2, "0")}:00` : ""}` : "",
        typeof p.use === "number" ? `${num(p.use)}% of ${p.against === "limit" ? "its published hourly limit" : "its own busiest hour of the past year"}` : "",
        p.curfew ? `Curfew ${p.curfew}` : ""].filter(Boolean),
      links: [{ label: "Busy hours", hint: "Transport > Congestion, this airport", href: `/transport?tab=congestion&part=airports&airport=${encodeURIComponent(String(p.icao ?? ""))}` }] };
  }
  const k = EVENT_KIND[String(p.kind)];
  return {
    title: `${k?.label ?? p.kind} · ${p.day}`,
    lines: [
      [p.place, p.admin1].filter(Boolean).filter((v, i, a) => a.indexOf(v) === i).join(", "),
      typeof p.deaths === "number" ? `${num(p.deaths)} killed${p.subkind ? ` · ${p.subkind}` : ""}` : String(p.subkind ?? ""),
      typeof p.actors === "string" && p.actors ? `Who: ${p.actors}` : "",
      typeof p.note === "string" ? p.note.slice(0, 400) : "",
      `Source: ${SOURCE_NAME[String(p.source)] ?? p.source}`,
    ].filter(Boolean),
    links: lookCloser(at.lat, at.lng, String(p.day ?? "")),
  };
}

// Castles, forts, palaces, pā and historic places: a colour per kind, grey once a ruin (in the
// map's year when a World-in-year map sets one: the map's global state "year"; today otherwise).
export const HISTORIC_COLOURS: Record<string, string> = {
  castle: "#7b3fa0", fort: "#c0392b", pa: "#2f7d55", palace: "#c08a12", house: "#8d5b3e", church: "#3466a8",
  temple: "#e0702a", tomb: "#33415c", carving: "#13958a", site: "#a39a2e", modern: "#c2366e", building: "#5f7380",
};
export const HISTORIC_WORDS: Record<string, string> = {
  castle: "Castle", fort: "Fort or fortress", pa: "Pā", palace: "Palace", house: "Manor or country house", church: "Cathedral or church",
  temple: "Temple, pagoda or shrine", tomb: "Tomb or burial ground", carving: "Cave temple or stone carving",
  site: "Ancient site or ruined city", modern: "Modern historic site", building: "Historic place",
};
export const HISTORIC_RUIN = "#9aa0a6";
const YEAR = ["global-state", "year"];
// D-PLACE: where most of a people's food came from (dplace_societies).
export const FOOD_COLOURS: Record<string, string> = { farming: "#d9932b", hunting: "#b5482b", fishing: "#2a7fa8", gathering: "#5e8a3a", herding: "#8a6a3a", mixed: "#868e96" };
export function historicColour(): ExpressionSpecification {
  return ["case",
    ["all", ["has", "ruin_y"], ["<=", ["get", "ruin_y"], ["coalesce", YEAR, 9999]]], HISTORIC_RUIN,
    ["match", ["get", "kind"], ...Object.entries(HISTORIC_COLOURS).flat(), HISTORIC_COLOURS.building]] as unknown as ExpressionSpecification;
}
// Today: all but the demolished. In a year: those built by then (a year known) and not yet gone; with the
// "undated" global state on (Settings: history_map_undated), also those with no known building year.
const UNDATED = ["global-state", "undated"];
export function historicFilter(): unknown[] {
  return ["case", ["==", ["typeof", YEAR], "number"],
    ["all", ["any", ["all", ["has", "built"], ["<=", ["get", "built"], YEAR]], ["all", ["!", ["has", "built"]], ["==", UNDATED, true]]],
      ["any", ["!", ["has", "gone_y"]], [">=", ["get", "gone_y"], YEAR]]],
    ["!=", ["get", "state"], "gone"]];
}
// The same test in code, for what the map counts (hexagons, "n in view"): is this place on the map for that year?
export function historicShown(p: Record<string, unknown> | null | undefined, year: number | null, undated: boolean): boolean {
  const q = p ?? {};
  if (typeof year !== "number") return q.state !== "gone";
  const built = q.built, gone = q.gone_y;
  if (typeof built === "number" ? built > year : !undated) return false;
  return typeof gone !== "number" || gone >= year;
}
