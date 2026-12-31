"use client";

import { registerMap } from "@/lib/record";
import { syncBuildings } from "@/lib/maplook";
import CityDive, { insideHref } from "@/components/cities/CityDive";
import { addCity3d, CITY3D, city3dAt, city3dHref, markCity3d, raiseCity3d, rememberBack, restyleCity3d } from "@/lib/city3d";
import { hexbin, scaleHexes, type Hex } from "@/lib/hexbin";
import { layerData as speedLayerData, layerDone as speedLayerDone, layerDropped as speedLayerDropped, layerStart as speedLayerStart } from "@/lib/speed";
import { EST_TAG, estimateHatchImage } from "@/lib/estimates";
import * as maplibregl from "maplibre-gl";
import type { ExpressionSpecification, FilterSpecification, GeoJSONSource, SymbolLayerSpecification } from "maplibre-gl";
import { featureFilter } from "@maplibre/maplibre-gl-style-spec";
import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { sparklineSvg } from "@/lib/charts";
import { cssVar, divergingRamp, sequentialRamp } from "@/lib/colors";
import { compact, dayText, formatValue } from "@/lib/format";
import type { CameraBus } from "@/lib/camera";
import { arc, countryCentres, countryShapes, countryShapesFine, countryShapesReach } from "@/lib/geo";
import { get, type Settings } from "@/lib/api";
import { DETAIL_LAYERS, detailsHref, hexNumber, layerName, layerSizes, type SizeOf } from "@/lib/layerDetails";
import CameraView, { type CameraProps } from "@/components/CameraView";
import RadioPlayer, { type RadioStation } from "@/components/RadioPlayer";
import Expandable from "@/components/Expandable";
import CameraWall from "@/components/CameraWall";
import PlaceHistory, { HISTORY_LAYERS } from "@/components/PlaceHistory";
import SiteCard, { SITE_LAYERS } from "@/components/SiteCard";
import { FIELD_KINDS, STEEL_ROUTES } from "@/lib/fields";
import { toggleWall } from "@/lib/cameraWall";
import { bigCaps, bigLayers, bigNow, DATED_BIG, hereCard, historicShown, LAYER_STYLE, layerData, layerSpec, layerLabel, windowData } from "@/lib/layers";
import { addDetail, baseMapStatus, LABEL_FONT, maxZoomFor, ONLINE_DOWN_NOTE, ONLINE_FONTS, onlineReachable, quietMapErrors, removeDetail } from "@/lib/basemap";
import { addLook, lookMaxZoom, removeLook, setReaching, syncCoastLines, tileUrl } from "@/lib/maplook";
import { applyMapStyle, styleLand, type MapStyle } from "@/lib/mapStyle";
import { DEPTH_LINE_MAXZOOM, depthLineLayers } from "@/lib/depthLines";
import { addGlobeButton, applyGlobe, noDataColour, SPACE } from "@/lib/globe";
import { MeasureTool, greatCircle } from "@/lib/measure";
import { readSettings, saveSettings, useSettings } from "@/lib/settings";
import { askHere } from "@/lib/spotting";
import { BADGE_MIN_ZOOM, ensureMapIcons, heightColour, planeBadgeFilter, planeBadgeLayout, watchPlaneBadges } from "@/lib/mapIcons";
import { journeyLines, journeyText, nowText, planeJourney, shipJourney, shipsAtQuery, shipSize, shipsTooBigQuery, sizeText } from "@/lib/ships";
import { LIVE_CACHE_MAX_AGE_MS, readLast, saveLast, withLast } from "@/lib/liveCache";
import { PlanePhotos } from "./PlanePhotos";
import HistoricCard from "./HistoricCard";
import WatchedPopup from "./WatchedPopup";
import { AirlineLogo, PlaneCard, PlaneFlag, ShipCard, type Plane } from "@/components/LiveTables";
import FlightProfile from "@/components/FlightProfile";
import { AirportRoutesCard, RouteCard, RoutesBar } from "@/components/Routes";
import { AirportCard, ChokepointCard, CityCard, DotCard, NextPortNote, PlaneNote, PortCard } from "@/components/MapCards";
import { setRoutesOpts } from "@/lib/routes";
import { applyPlaceLook, PLACE_LOOK, withLatScale } from "@/lib/placeIcons";
import { MAP_LAYERS } from "@/lib/workspace";
import { COUNTRY_SPIKE, SPIKES, spikeColour, spikeFeatures, spikeLayer, type SpikeLook, spikeTopLayer, type SpikeTop, topFeatures, topTranslate, watchSpikeImages } from "@/lib/spikes";
import { EMPTY as EMPTY_QUERY, queryHref } from "@/lib/query";
import { LANDUSE_LAYER, MAP_SITES, syncLandUse, syncSiteOutlines, watchPortLand, withCompanions } from "@/lib/siteOutlines";
import { FUEL_COLOURS } from "@/lib/fuels";
import { metalFilter } from "@/lib/mines";
import { ownClickAt, ownClickTook, takeClick } from "@/lib/mapOwn";
import { ohmClickAt } from "@/lib/ohm";
import { KeyCard, Legend, PlaneColourKey } from "@/components/MapKey";
import { startMap } from "@/lib/startmap";

// MapLibre's worker file, copied into public/ on npm install (scripts/copy-maplibre-worker.mjs).
if (typeof window !== "undefined") maplibregl.setWorkerUrl(`/maplibre/maplibre-gl-worker.mjs?v=${maplibregl.getVersion()}`);

type Value = { entity_id: string; value: number; status: string; text?: string }; // text: what the hover card says instead of the number

// Ships: chokepoints in view where far fewer ships are heard than IMF PortWatch counts passing
// (free AIS receivers barely reach the Red Sea, for one), said so the gap isn't read as an empty sea.
type Coverage = { name: string; daily: number; heard_day: number };
function coverageNote(fc: GeoJSON.FeatureCollection): string {
  const cov = (fc as { coverage?: Coverage[] }).coverage;
  if (!cov?.length) return "";
  const parts = cov.slice(0, 3).map((c) => `${c.name} about ${Math.round(c.daily).toLocaleString()} a day pass, ${c.heard_day.toLocaleString()} heard in the last day`);
  return `. Few ships heard here (${parts.join("; ")}): free AIS receivers barely reach these waters, so most ships are missing from the map, not from the sea. Radar ship spots shows ships seen from space.`;
}

export type PickEvent = { shift: boolean; double: boolean; lngLat: [number, number] };
// Caps a popup card's height to the room between its point and the map's edge (at least 140px).
// A layer's filter (hidden kinds); a plane layer's flag-and-logo badges follow it too.
const badgeFlags = () => readSettings().planes_badges !== false;
const badgeLogos = () => readSettings().planes_logos !== false;
// Symbols in place dots and real sizes close in (Settings > Map page; the Layers panel).
const placeOpts = () => { const s = readSettings(); return { icons: s.map_place_icons !== false, real: s.map_real_size === true }; };

function setLayerFilter(m: maplibregl.Map, lid: string, f: unknown[] | null | undefined) {
  m.setFilter(lid, (f ?? null) as maplibregl.FilterSpecification | null);
  if (m.getLayer(`${lid}-icon`)) m.setFilter(`${lid}-icon`, (f ?? null) as maplibregl.FilterSpecification | null);
  if (m.getLayer(`${lid}-badge`)) {
    const own = planeBadgeFilter(badgeFlags(), badgeLogos());
    m.setFilter(`${lid}-badge`, (f ? ["all", own, f] : own) as maplibregl.FilterSpecification);
  }
}

// Flags and airline logos beside planes when zoomed in (Layers panel or Settings > Transport turn each off).
function planeBadges(m: maplibregl.Map, f?: unknown[] | null) {
  const lid = "ov-live_planes", bid = `${lid}-badge`;
  if (m.getLayer(bid)) m.removeLayer(bid);
  if (!m.getLayer(lid) || !(badgeFlags() || badgeLogos())) return;
  m.addLayer({ id: bid, type: "symbol", source: lid, minzoom: BADGE_MIN_ZOOM,
    layout: planeBadgeLayout(badgeFlags(), badgeLogos()) as maplibregl.SymbolLayerSpecification["layout"] });
  const own = planeBadgeFilter(badgeFlags(), badgeLogos());
  const extra = f ?? (m.getFilter(lid) as unknown[] | null | undefined);
  m.setFilter(bid, (extra ? ["all", own, extra] : own) as maplibregl.FilterSpecification);
}

function fitOverlay(m: maplibregl.Map, mk: maplibregl.Marker) {
  const el = mk.getElement();
  const pt = m.project(mk.getLngLat());
  const h = m.getContainer().clientHeight;
  const gap = 12 + Number(el.dataset.dy || 0);
  const room = el.dataset.v === "top" ? h - pt.y - gap : pt.y - gap;
  el.style.setProperty("--overlay-max", `${Math.max(140, Math.round(room))}px`);
}

// React content drawn on the map at a place, moving with it (popups).
export type Overlay = { key: string; lng: number; lat: number; shift?: number; node: React.ReactNode };
// Every country's values over the years, for a trend line in the hover tooltip.
export type Spark = { years: number[]; rows: Record<string, (number | null)[]>; upTo: number };
type Props = {
  values: Value[];
  unit: string;
  decimals: number;
  diverging: boolean;
  // A click on a country. With doubleClick, a single click waits a moment so a
  // double click can be told apart (and the map no longer zooms on double click).
  onPick: (iso3: string, e: PickEvent) => void;
  doubleClick?: boolean;
  overlays?: Overlay[];
  spark?: Spark | null;
  zoomTo?: number; // let the map zoom at least this far (a sharp picture under it)
  ownView?: boolean; // the page moves the camera itself: the map does not jump to the chosen centre when settings arrive
  onMap?: (m: maplibregl.Map | null) => void; // for pictures of the map
  selected?: string[];
  fill?: boolean; // fill the parent's height instead of the fixed page height
  scale?: Scale; // a colour scale shared with other maps; default: this map's own
  hovered?: string | null; // a country hovered in a linked panel
  onHover?: (iso3: string | null) => void;
  // Map position: shared with the group's other maps when linked, and always remembered by panel id.
  camera?: { bus: CameraBus; id: string; group: string; linked?: boolean } | null;
  layers?: string[]; // overlays to draw over the countries (ids in the layers table)
  points?: MapPoint[]; // places to mark (cities on the Cities page), sized by size
  fitPoints?: boolean; // zoom to the points whenever they change
  pointsTop?: number; // the size drawn biggest (default the biggest point): fixed over years, so growth shows
  // A click on a city dot (the points, or the "Major cities" layer); default: open the city's page.
  onCity?: (cityId: string) => void;
  // A click on a dot or line of a map layer: the page may take it (a port picked in the list beside the map) by
  // returning true, in place of the layer's own card.
  onFeature?: (layer: string, props: Record<string, unknown>) => boolean | void;
  lines?: MapLine[]; // routes between countries (trade on the Sectors page), width by value
  layerFilter?: Record<string, unknown[] | null>; // a MapLibre filter per overlay (storm tracks by year)
  // Picture tiles under the countries (sea temperatures on the Climate page), and boxes drawn on top.
  // over: drawn above the country colours (climate zones, smoke) rather than under them; several may be given.
  raster?: RasterTiles | RasterTiles[] | null;
  boxes?: { name: string; west: number; south: number; east: number; north: number }[];
  // Countries outlined in a colour (CrisisWatch's month), with a line for the hover text.
  outlines?: MapOutline[];
  // Markers at places (events, news), solid or hollow, with hover text; a click opens href
  // (or, with onMark, hands the mark's key to the page instead; "only": and the country under it stays shut; onMark returning false lets href open as usual).
  marks?: MapMark[];
  historyYear?: number | null; // the World-in-year map's year: historic places standing then (none: today)
  onMark?: (key: string) => boolean | "only" | void;
  // News dots, groups and country badges (see MapNews); a single dot's click goes to onMark, a group's or a
  // badge's to onNews with the keys it holds and a title for the list.
  news?: MapNews | null;
  onNews?: (keys: string[], title: string) => void;
  // Extra legend entries for outlines and markers.
  legend?: { label: string; color: string; shape: "dot" | "ring" | "outline" }[];
  hideScale?: boolean; // colours stand for categories, so the number legend would mislead
  // Shapes drawn over the countries (borders of past states on the Long history page): each
  // feature's properties give color, opacity (0-1), label (hover HTML), sort (higher on top), key.
  areas?: { key: string; data: GeoJSON.FeatureCollection } | null;
  onArea?: (key: string) => void; // a click on one of the areas
  // Routes as dated stops joined by straight lines (voyages), with a dot at each stop.
  paths?: MapPath[];
  pictures?: boolean; // relief, satellite or night lights under the colours when chosen (Settings > Maps); off for small maps
  look?: Settings["map_look"] | null; // a picture under this map whatever Settings > Maps says (the Spotting maps' Satellite background)
  hexOn?: string[]; // layers this map always counts in hexagons, whatever Settings > Map says (the panel's own choice)
  // A plain click on the map that hits no marker, dot or city (weather layers on): that place, in place of
  // the country's popup or selection. Shift-click still picks the country.
  onPoint?: ((lngLat: [number, number]) => void) | null;
  // Country outlines (default on). Off for the world map with "None (plain map)" picked, so only the
  // base map and layers show (Settings > Maps > Borders on the plain map).
  borders?: boolean;
  // The map page's key: a card over the map's corner that folds to a chip, whose parts can be clicked
  // (left out: the key is drawn under the map as before).
  mapKey?: MapKey | null;
  // The cartogram layer: a circle or square per country sized by a figure (lib/cartogram), with the
  // countries underneath kept in colour, faded or plain. A click on one picks its country.
  cartogram?: MapCartogram | null;
  // Layers drawn as upright spikes instead of dots (ids in lib/spikes SPIKES), and the country figure as one
  // spike per country (lib/spikes). The dots stay, see-through, for hover and click.
  spikes?: { layers: string[]; country: boolean } | null;
  // Countries whose figure sources disagree about (lib/sure): light hatching over their colour.
  hatched?: string[];
  // The map's style (lib/mapStyle): "" the app's own light look, "deep" Deep Water, "signal" Signal.
  mapStyle?: MapStyle;
};

export type MapCartogram = { key: string; shapes: GeoJSON.FeatureCollection; labels: GeoJSON.FeatureCollection; fills?: GeoJSON.FeatureCollection | null; under: "c" | "f" | "p" };

// A layer on the map as the key lists it (key: the layer's letter on the map page).
export type MapKeyLayer = { key: string; id?: string; label: string; color: string; hidden: boolean; details?: string | null };
export type MapKey = {
  open: boolean;
  onOpen: (open: boolean) => void;
  title: string; // what the colours show, and the year
  layers: MapKeyLayer[];
  // toggle: hide for now or show again; only: hide all the others; settings: open the Layers panel at it.
  onLayer: (key: string, act: "toggle" | "only" | "all" | "settings") => void;
  info?: React.ReactNode; // the source line, behind the card's i
  unitHelp?: React.ReactNode; // the indicator's help card, beside the unit
  onSelect?: (isos: string[]) => void; // "Select these" for the countries in the picked bands
  onCounts?: (layer: string) => void; // a live layer's count clicked (open its table)
  extra?: React.ReactNode; // more under the layers (the cartogram's sizes)
};

// letter: the map page layer it draws (so the Layers panel's "How solid" slider can change its opacity).
// contours: tiles are depth line vector tiles (lib/depthLines), drawn as lines with their depths, not a picture.
// Natural Earth layers whose areas carry their names (at the label points the API adds), and the names' colours.
const NE_NAME_COLOUR: Record<string, string> = {
  ne_disputed: "#a61e1e", ne_subunits: "#6b4f2a", ne_lakes: "#1d5f8a", ne_ice: "#3f6f95", ne_playas: "#7a6233",
};
export type RasterTiles = { tiles: string; attribution: string; maxzoom?: number; minzoom?: number; over?: boolean; opacity?: number; letter?: string; contours?: boolean };

// curve: draw each leg along the great circle (the shortest way over the globe) rather than straight on the map.
export type MapPath = { key: string; color: string; label: string; stops: { lng: number; lat: number; label: string }[]; curve?: boolean };

export type MapOutline = { entity: string; color: string; label: string };
// text: a name written beside the mark (keep to a few marks, or the map gets crowded).
export type MapMark = { key: string; lng: number; lat: number; color: string; hollow?: boolean; r?: number; opacity?: number; label: string; href?: string; text?: string };

// News on the map, kept tidy: stories placed on a town are dots that merge into a numbered group when they touch
// (split again as you zoom in); stories known only by country are one badge per country with their number. Groups
// and badges are rings in the colours of their slots (Newsdesk themes, News watch), sized by how many they hold.
export type MapNewsDot = { key: string; lng: number; lat: number; slot: number; r: number; opacity: number; hollow?: boolean; label: string };
export type MapNewsBadge = { key: string; lng: number; lat: number; slots: number[]; opacity: number; label: string; title: string; keys: string[] };
export type MapNews = { colors: string[]; dots: MapNewsDot[]; badges: MapNewsBadge[] };

// fromAt/toAt place an end at a point (a base, a capital) instead of the country's centre; color and
// dash draw it in its own colour (dashed for "claimed" or "theirs here").
export type MapLine = { from: string; to: string; value: number; text?: string; fromAt?: [number, number]; toAt?: [number, number]; color?: string; dash?: boolean; width?: number };

export type MapPoint = { id: string; name: string; lng: number; lat: number; size: number; text?: string; capital?: boolean; color?: string };

export type Scale = { breaks: number[]; colors: string[] };

// Seven classes at quantiles of this year's values; a diverging indicator gets
// three classes each side of zero (red below, blue above) so the sign reads at a glance.
export function makeScale(values: number[], diverging: boolean): Scale {
  const sorted = [...values].sort((a, b) => a - b);
  const q = (p: number) => sorted[Math.min(sorted.length - 1, Math.max(0, Math.floor(p * (sorted.length - 1))))];
  if (!sorted.length) return { breaks: [], colors: [] };
  if (diverging) {
    const neg = sorted.filter((v) => v < 0);
    const pos = sorted.filter((v) => v > 0);
    const at = (arr: number[], p: number) => arr.length ? arr[Math.floor(p * (arr.length - 1))] : 0;
    const ramp = divergingRamp();
    const breaks = [at(neg, 0.33), at(neg, 0.67), 0, at(pos, 0.33), at(pos, 0.67)];
    return strictlyIncreasing(breaks, [...ramp.slice(0, 3), ...ramp.slice(4)]);
  }
  return strictlyIncreasing([1, 2, 3, 4, 5, 6].map((i) => q(i / 7)), sequentialRamp());
}

// MapLibre's step expression needs strictly increasing stops; drop repeats
// (few distinct values, or no values on one side of zero) with their colours.
function strictlyIncreasing(breaks: number[], colors: string[]): Scale {
  const out: Scale = { breaks: [], colors: [colors[0]] };
  breaks.forEach((b, i) => {
    if (!out.breaks.length || b > out.breaks[out.breaks.length - 1]) {
      out.breaks.push(b);
      out.colors.push(colors[i + 1]);
    }
  });
  return out;
}

// Zoom from which the world map draws the finer country outlines.
const FINE_FROM = 3.5;

// focus: the bands picked in the key (their index; -1 for no data); the rest are drawn pale.
function colorExpression(scale: Scale, noData = cssVar("--no-data"), focus: number[] = []): ExpressionSpecification | string {
  const pale = cssVar("--no-data");
  const keep = (i: number, c: string) => (!focus.length || focus.includes(i) ? c : pale);
  const nd = focus.length ? (focus.includes(-1) ? cssVar("--ink-2") : pale) : noData;
  if (!scale.breaks.length) return scale.colors[0] ? keep(0, scale.colors[0]) : nd;
  const steps: (number | string)[] = [keep(0, scale.colors[0])];
  scale.breaks.forEach((b, i) => steps.push(b, keep(i + 1, scale.colors[i + 1])));
  return ["case", ["has", "value"], ["step", ["get", "value"], ...steps] as unknown as ExpressionSpecification,
    nd] as ExpressionSpecification;
}

// Which band of the scale a value falls in (as the map's step colours it).

// The Power plants layers showing only the fuels picked in the key ("Other" for any not listed).
function fuelFilter(picked: string[]): unknown[] | null {
  if (!picked.length) return null;
  const named = picked.filter((f) => f !== "Other");
  const listed = ["in", ["get", "fuel"], ["literal", FUEL_COLOURS.map(([f]) => f)]];
  const parts: unknown[] = [];
  if (named.length) parts.push(["in", ["get", "fuel"], ["literal", named]]);
  if (picked.includes("Other")) parts.push(["!", listed]);
  return parts.length === 1 ? parts[0] as unknown[] : ["any", ...parts];
}

// A short id for a picture layer's tiles (MapLibre ids can't hold the whole URL comfortably).
function hashKey(t: string): string {
  let h = 5381;
  for (let i = 0; i < t.length; i++) h = ((h * 33) ^ t.charCodeAt(i)) >>> 0;
  return h.toString(36);
}

// A source of spike features drawn as spikes (lib/spikes), with the tallest one's label: added or refreshed,
// above every other overlay (just under the hover and selection outlines).
function putSpikes(m: maplibregl.Map, sid: string, fc: GeoJSON.FeatureCollection, top: SpikeTop, colour: ExpressionSpecification | string, width: number) {
  const tid = `${sid}-top`;
  const src = m.getSource(sid) as GeoJSONSource | undefined;
  if (src) src.setData(fc);
  else m.addSource(sid, { type: "geojson", data: fc });
  const spec = spikeLayer(sid, sid, colour, width) as SymbolLayerSpecification;
  if (m.getLayer(sid)) m.setLayoutProperty(sid, "icon-image", spec.layout!["icon-image"]);
  else m.addLayer(spec, m.getLayer("hover") ? "hover" : undefined);
  const tsrc = m.getSource(tid) as GeoJSONSource | undefined;
  if (tsrc) tsrc.setData(topFeatures(top));
  else m.addSource(tid, { type: "geojson", data: topFeatures(top) });
  if (!m.getLayer(tid)) m.addLayer(spikeTopLayer(tid, tid), m.getLayer("hover") ? "hover" : undefined);
  m.setPaintProperty(tid, "text-translate", topTranslate(top));
}
// The points a layer's filter keeps (the time window, fuels picked...), so its spikes stand for what its dots would show.
function shownBy(fc: GeoJSON.FeatureCollection, filter: unknown[] | null | undefined, zoom: number): GeoJSON.FeatureCollection {
  if (!filter) return fc;
  try {
    const f = featureFilter(filter as FilterSpecification, "spikes");
    return { ...fc, features: fc.features.filter((x) => f.filter({ zoom }, { type: "Point", properties: x.properties ?? {} })) };
  } catch { return fc; }
}
function removeSpikes(m: maplibregl.Map, sid: string) {
  for (const id of [`${sid}-top`, sid]) {
    if (m.getLayer(id)) m.removeLayer(id);
    if (m.getSource(id)) m.removeSource(id);
  }
}
// A layer's spikes off: its dots shown again as their style draws them.
function dropSpikes(m: maplibregl.Map, id: string) {
  const sid = `sp-${id}`;
  if (!m.getLayer(sid)) return;
  removeSpikes(m, sid);
  const lid = `ov-${id}`;
  const layer = m.getLayer(lid);
  if (layer?.type === "circle") {
    const paint = LAYER_STYLE[id].paint() as Record<string, unknown>;
    if (PLACE_LOOK[id]) applyPlaceLook(m, id, lid, paint, placeOpts());
    else {
      m.setPaintProperty(lid, "circle-opacity", (paint["circle-opacity"] ?? 1) as never);
      m.setPaintProperty(lid, "circle-stroke-opacity", (paint["circle-stroke-opacity"] ?? 1) as never);
    }
    if (PLACE_LOOK[id]) m.setPaintProperty(lid, "circle-stroke-opacity", (paint["circle-stroke-opacity"] ?? 1) as never);
  }
  if (m.getLayer(`${lid}-icon`)) m.setLayoutProperty(`${lid}-icon`, "visibility", "visible");
}

const LIVE_NAME: Record<string, string> = { live_ships: "Ships", live_planes: "Planes", live_military: "Military planes", live_trains: "Trains" };

const NO_HEX_ON: string[] = [];

// Layers drawn over the map by their own components (peoples, trade routes, wars) that say what they are on hover.
const OWN_HOVER = ["warbattles", "warheads", "warmoves", "warold", "warfront", "oldroutes-land", "oldroutes-sea", "oldroutes-voyage", "oldroads", "oldpeople-names", "oldpeople-faint", "oldpeople"];

export default function WorldMap({
  values, unit, decimals, diverging, onPick, selected = [], fill = false, scale: shared, hovered = null, onHover, camera = null,
  doubleClick = false, overlays = [], spark = null, onMap, ownView = false, zoomTo = 0, layers: layersAsked = [], points, fitPoints = false, pointsTop, onCity, onFeature, lines, layerFilter, historyYear = null,
  raster = null, boxes = [], outlines, marks, onMark, news = null, onNews, legend = [], hideScale = false, areas = null, onArea, paths,
  pictures = true, look: lookOver = null, hexOn = NO_HEX_ON, onPoint = null, borders = true, mapKey = null, cartogram = null, spikes = null, hatched = [], mapStyle = "",
}: Props) {
  const styleRef = useRef(mapStyle);
  styleRef.current = mapStyle;
  const pointPick = useRef(onPoint);
  pointPick.current = onPoint;
  const areaPick = useRef(onArea);
  areaPick.current = onArea;
  const markPick = useRef(onMark);
  markPick.current = onMark;
  const newsPick = useRef(onNews);
  newsPick.current = onNews;
  // Swatch colours come from CSS variables, which the server can't read: drawn after hydration only.
  const [hydrated, setHydrated] = useState(false);
  useEffect(() => setHydrated(true), []);
  // A clicked river, basin, cable, pipeline or chokepoint: its card and the countries that rely on it.
  const [info, setInfo] = useState<FeatureInfo | null>(null);
  const [full, setFull] = useState<FeatureInfo["detail"] | null>(null); // a clicked ship's or plane's full card
  const [notes, setNotes] = useState<Record<string, string>>({});
  // Live layers' status for the badge on the map: asking now, how many came back and when, or the error.
  const [liveState, setLiveState] = useState<Record<string, { loading: boolean; since?: number; at?: number; count?: number; error?: string; every: number }>>({});
  const askNow = useRef<Record<string, () => void>>({}); // id -> ask a live layer again now (the chip's 'Try again')
  const [, setTick] = useState(0);
  useEffect(() => {
    if (!Object.keys(liveState).length) return;
    const t = setInterval(() => setTick((n) => n + 1), 5000);
    return () => clearInterval(t);
  }, [Object.keys(liveState).length > 0]); // eslint-disable-line react-hooks/exhaustive-deps
  // Why the map detail isn't the one picked in Settings (online tiles not answering), and a way to try again.
  const [detailNote, setDetailNote] = useState<string | null>(null);
  // Which map detail is on ("plain" for none), for the reaching coasts below.
  const [detailShown, setDetailShown] = useState<string>("plain");
  const [detailTry, setDetailTry] = useState(0);
  // The clicked ship's or plane's path (solid) and the line on to where it is going (dashed).
  const drawJourney = useRef<(fc: GeoJSON.FeatureCollection | null) => void>(() => {});
  const ovData = useRef<Record<string, GeoJSON.FeatureCollection>>({}); // each overlay's points as last drawn (for its spikes)
  const spikeSync = useRef<(id: string) => void>(() => {});
  const hexSync = useRef<(id: string) => void>(() => {}); // hexagons for crowded dot layers (lib/hexbin)
  const featurePick = useRef<(layer: string, p: Record<string, unknown>, at: { lng: number; lat: number }, ctrl?: boolean) => void>(() => {});
  featurePick.current = (layer, p, at, ctrl) => {
    const st = LAYER_STYLE[layer];
    if (st?.click === "here") {
      const c = hereCard(layer, p, at);
      const detail = layer === "live_military" && p.id
        ? { kind: "plane" as const, id: String(p.id), plane: { ...p, id: String(p.id), lat: at.lat, lon: at.lng, military: true } as unknown as Plane } : undefined;
      const site = SITE_LAYERS.has(layer) ? { at, name: typeof p.name === "string" ? p.name : undefined } : undefined;
      setInfo({ layer, title: c.title, lines: c.lines, links: c.links, detail, image: c.image, radio: c.radio, site,
        dot: site ? { at, name: site.name } : undefined });
      if (layer === "live_trains" && p.id) {  // its path over the last two hours, drawn like a ship's
        get<{ path: [number, number, number][] }>(`/live/trains/${encodeURIComponent(String(p.id))}`).then((t) => {
          const coords = (t.path ?? []).map((r) => [r[1], r[2]]);
          drawJourney.current(coords.length >= 2 ? { type: "FeatureCollection", features: [
            { type: "Feature", properties: { part: "path" }, geometry: { type: "LineString", coordinates: coords } }] } : null);
        }).catch(() => {});
      }
      return;
    }
    if (st?.click === "journey") {
      const plane = layer === "live_planes";
      const title = plane ? String(p.callsign ?? p.id ?? "Plane") : String(p.name ?? `Ship ${p.id}`);
      const head = hoverLines(layerLabel(layer, p)).slice(1).filter((l) => !l.startsWith("Click"));
      if (!plane && typeof p.quiet === "number") {  // a ship not heard lately, drawn faded
        const h = p.quiet as number, ago = h < 48 ? `${Math.round(h)} hours` : `${Math.round(h / 24)} days`;
        head.unshift(p.estimated
          ? `Not heard for ${ago}: shown where it would be now${p.at_port ? " (it should have reached its port)" : ""}, moved along its way by sea to the port it named at its last speed (an estimate)`
          : `Not heard for ${ago}: shown where it was last heard`);
      }
      const links = [{ label: plane ? "Planes table" : "Ships table", href: `/live?tab=${plane ? "planes" : "ships"}&id=${encodeURIComponent(String(p.id ?? ""))}`,
        hint: "Every detail, and the others in the table" }];
      const detail = plane
        ? { kind: "plane" as const, id: String(p.id), plane: { ...p, id: String(p.id), lat: at.lat, lon: at.lng } as unknown as Plane }
        : { kind: "ship" as const, id: String(p.id) };
      setInfo({ layer, title, lines: [...head, "Finding where from and to…"], links, detail,
        ...(plane ? { badges: { flag: p.flag ? String(p.flag) : null, country: p.country ? String(p.country) : null,
          airline: p.airline_code ? String(p.airline_code) : null, airlineName: p.airline ? String(p.airline) : null } } : {}) });
      const ask = plane ? planeJourney(String(p.id), p.callsign ? String(p.callsign) : null, at.lng, at.lat) : shipJourney(String(p.id));
      ask.then((j) => {
        drawJourney.current(journeyLines(j, at, plane));
        setInfo((cur) => (cur && cur.title === title ? { ...cur, lines: [...head, ...journeyText(j, plane), ...(plane ? nowText(j.now) : [])],
          ...(plane ? { photo: { id: String(p.id), reg: j.aircraft?.registration ?? (p.reg ? String(p.reg) : null) } } : {}),
          ...(plane && j.profile?.length ? { profile: { rows: j.profile, from: j.profile_from ?? null } } : {}),
          ...(plane && j.airline && !cur.badges?.airline ? { badges: { ...cur.badges, airline: j.airline.code, airlineName: j.airline.name } } : {}),
          ...(plane ? { planeNote: { callsign: p.callsign ? String(p.callsign).trim() : null,
            dest: (() => { const r = j.route?.airports ?? []; const d = r.length >= 2 ? r[r.length - 1] : null; return d ? { lat: d.lat, lon: d.lon, name: d.city ?? d.name } : null; })() } } : {}),
          ...(!plane && j.port && typeof j.port.lat === "number" && typeof j.port.lon === "number"
            ? { nextPort: { lat: j.port.lat, lon: j.port.lon, name: j.port.name, ship: String(p.id) } } : {}) } : cur));
        if (!plane) shipSize(String(p.id)).then((sz) => setInfo((cur) => (cur && cur.title === title ? { ...cur, lines: [...cur.lines ?? [], ...sizeText(sz)] } : cur))).catch(() => {});
      }).catch(() => setInfo((cur) => (cur && cur.title === title ? { ...cur, lines: [...head, "Could not find where from and to."] } : cur)));
      return;
    }
    if (st?.click === "camera") {
      // The map hands back lists (a station's pictures, Windy's categories) as JSON text.
      const cam = Object.fromEntries(Object.entries(p).map(([k, v]) => {
        if (typeof v === "string" && v.startsWith("[")) { try { return [k, JSON.parse(v)]; } catch { /* plain text */ } }
        return [k, v];
      })) as CameraProps;
      if (ctrl && !cam.page_only) { toggleWall({ ...cam, lng: at.lng, lat: at.lat }); return; }  // ctrl-click: straight onto the camera wall
      setInfo({ layer, title: String(p.name ?? "Camera"), camera: { ...cam, lng: at.lng, lat: at.lat } as CameraProps });
      return;
    }
    if (st?.click === "route") {
      drawJourney.current(null);
      if (layer === "routes_airports") {
        setRoutesOpts({ airport: String(p.icao ?? p.id ?? "") });
        setInfo({ layer, title: `${p.name ?? p.icao}${p.iata ? ` (${p.iata})` : ""}: routes flown`, airport: String(p.icao ?? p.id ?? "") });
      } else {
        setInfo({ layer, title: `${p.a_name} – ${p.b_name}`, route: { a: String(p.a), b: String(p.b) } });
      }
      return;
    }
    if (st?.click === "historic") {
      drawJourney.current(null);
      setInfo({ layer, title: String(p.name ?? "Historic place"), historic: String(p.id ?? "") });
      return;
    }
    if (st?.click === "chokepoint") {
      const choke = { id: String(p.id ?? p.name ?? ""), name: String(p.name ?? "Chokepoint") };
      setInfo({ layer, title: choke.name, chokepoint: choke });
      get<{ countries: { id: string; name: string }[]; note?: string }>(`/depends/chokepoints/${encodeURIComponent(String(p.name ?? ""))}`)
        .then((d) => setInfo((cur) => (cur && cur.title === choke.name ? { ...cur, countries: d.countries } : cur)))
        .catch(() => {});
      return;
    }
    setInfo({ layer, title: String(p.name ?? "…"), loading: true });
    get<GeoCard>(`/geo/${layer}/${encodeURIComponent(String(p.id ?? ""))}`).then((d) => setInfo(cardOf(layer, d))).catch(() => setInfo(null));
  };
  const outlineText = useRef<Map<string, string>>(new Map());
  outlineText.current = new Map((outlines ?? []).map((o) => [o.entity, o.label]));
  const cityPick = useRef(onCity);
  cityPick.current = onCity;
  const layerPick = useRef(onFeature);
  layerPick.current = onFeature;
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const [diveMap, setDiveMap] = useState<maplibregl.Map | null>(null);
  const [watchAt, setWatchAt] = useState<{ lon: number; lat: number } | null>(null);   // right-click > Satellite pictures of this spot
  const onLoad = useRef<(() => void)[]>([]); // work waiting for the country layers
  const geo = useRef<GeoJSON.FeatureCollection | null>(null);
  // Zoomed in past FINE_FROM, the countries switch to finer outlines (and keep them).
  const [fineShapes, setFineShapes] = useState(false);
  // ... and, with map detail on and nothing under the colours, the finer outlines whose coasts
  // reach out to sea, cut at the real coast by the detail's water (lib/geo countryShapesReach).
  const reachGeo = useRef<GeoJSON.FeatureCollection | null>(null);
  const [useReach, setUseReach] = useState(false);
  const reachOn = useRef(false);
  reachOn.current = useReach;
  const pick = useRef(onPick);
  pick.current = onPick;
  const settings = useSettings();
  // The layers asked for, and those that come with them (plant grounds with the power plants, while Site outlines is ticked).
  const askedKey = layersAsked.join(",");
  const layers = useMemo(() => {
    const got = withCompanions(layersAsked, settings.map_site_outlines !== false);
    return got.includes("routes_flown") && !got.includes("routes_airports") ? [...got, "routes_airports"] : got; // its airports come with it
  },
    [askedKey, settings.map_site_outlines]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const m = map.current;
    if (m?.getLayer("ov-live_planes")) planeBadges(m);
  }, [settings.planes_badges, settings.planes_logos]);
  useEffect(() => {
    const m = map.current;
    if (!m || !m.getStyle()) return;
    for (const id of ["live_planes", "live_military"]) {
      const paint = LAYER_STYLE[id].paint() as Record<string, unknown>;
      if (m.getLayer(`ov-${id}`)) m.setPaintProperty(`ov-${id}`, "icon-color", paint["icon-color"] as never);
    }
  }, [settings.plane_colour_by]);
  useEffect(() => {
    if (map.current?.getStyle()) restyleCity3d(map.current);
  }, [settings.map_city3d_colour, settings.map_city3d_names]);
  useEffect(() => {
    if (map.current?.getLayer(`ov-${CITY3D}`)) window.dispatchEvent(new CustomEvent("wm-city3d-least"));
  }, [settings.map_city3d_least]);
  useEffect(() => {
    const m = map.current;
    if (!m || !m.getStyle()) return;
    for (const id of Object.keys(PLACE_LOOK)) {
      const lid = `ov-${id}`;
      if (m.getLayer(lid)) applyPlaceLook(m, id, lid, LAYER_STYLE[id].paint() as Record<string, unknown>, placeOpts());
    }
  }, [settings.map_place_icons, settings.map_real_size]);
  // Places' grounds from the map detail (Settings > Map page, "Site outlines from the map").
  const layersOn = useRef<string[]>([]);
  layersOn.current = layers;
  // ... and the Land use (from the map) layer, under them.
  const sites = () => {
    const m = map.current;
    if (!m?.getLayer("line")) return;
    const s = readSettings();
    syncSiteOutlines(m, layersOn.current, s.map_site_outlines !== false);
    syncLandUse(m, layersOn.current.includes(LANDUSE_LAYER), (s.map_landuse_hidden ?? "").split(",").filter(Boolean));
    syncBuildings(m, !!(pictures && s.map_3d && s.map_3d_buildings !== false));
  };
  useEffect(() => { sites(); }, [settings.map_site_outlines, settings.map_landuse_hidden, settings.map_3d, settings.map_3d_buildings, layers.join(",")]); // eslint-disable-line react-hooks/exhaustive-deps
  const aiOn = useRef(true);
  aiOn.current = settings.ai_enabled !== false;
  const { base_map: baseMap, map_centre: mapCentre } = settings;
  const look = {
    map_look: lookOver ?? (pictures ? settings.map_look : "plain"), relief_style: settings.relief_style, relief_shading: settings.relief_shading,
    map_colours_over: settings.map_colours_over, night_year: settings.night_year, land_cover_year: settings.land_cover_year, map_3d: pictures && settings.map_3d,
    map_3d_exaggeration: settings.map_3d_exaggeration, map_tiles: settings.map_tiles, sharp_outside_nz: settings.sharp_outside_nz,
  } as const;
  const lookKey = JSON.stringify(look);
  // The world as a globe (the Globe button on the map; Settings > Maps), on the full-size maps only.
  const globeLook = { globe: pictures && settings.map_globe === true, space: settings.globe_space !== false, grid: settings.globe_grid !== false };
  const globeKey = JSON.stringify(globeLook);
  const globeOn = useRef(globeLook.globe);
  globeOn.current = globeLook.globe;
  const globeShow = useRef<((on: boolean) => void) | null>(null);
  const hover = useRef(onHover);
  hover.current = onHover;
  const dbl = useRef(doubleClick);
  dbl.current = doubleClick;
  const sparkRef = useRef(spark);
  sparkRef.current = spark;

  const own = useMemo(() => makeScale(values.map((v) => v.value), diverging), [values, diverging]);
  const scale = shared ?? own;
  const byIso = useMemo(() => new Map(values.map((v) => [v.entity_id, v])), [values]);
  // Bands picked in the key (and one only hovered), and power plant fuels picked: what the map draws only.
  const [focus, setFocus] = useState<number[]>([]);
  const [preview, setPreview] = useState<number | null>(null);
  const [fuels, setFuels] = useState<string[]>([]);
  const [metals, setMetals] = useState<string[]>([]);
  const scaleKey = JSON.stringify(scale.breaks);
  useEffect(() => { setFocus([]); setPreview(null); }, [scaleKey, mapKey === null]);
  const shownFocus = preview !== null ? [preview] : focus;
  const focusKey = shownFocus.join(",");

  useEffect(() => {
    if (!el.current) return;
    const m = startMap({
      container: el.current,
      style: {
        version: 8,
        glyphs: ONLINE_FONTS, // so our own labels show on the plain map too; local detail swaps in local fonts
        sources: {},
        layers: [{ id: "bg", type: "background", paint: { "background-color": cssVar("--surface") } }],
      },
      // Fit the inhabited world to whatever size the map's box is: Europe and Africa in the
      // middle, or the Pacific (the same span moved half way round, New Zealand near the middle).
      bounds: mapCentre === "atlantic" ? [[-170, -56], [180, 78]] : [[10, -56], [360, 78]],
      minZoom: -1, // small boxes (half-width cards, phones) can still show the whole world
      maxZoom: 7,
      attributionControl: { compact: true, customAttribution: "Borders: Natural Earth" },
      renderWorldCopies: true, // drag round the globe without running off the edge
    });
    if (!m) return;
    registerMap(m);
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    if (pictures) globeShow.current = addGlobeButton(m, () => globeOn.current, (on) => { saveSettings({ map_globe: on }).catch(() => undefined); });
    quietMapErrors(m, () => setDetailNote((cur) => cur ?? `${ONLINE_DOWN_NOTE} some of it is missing.`));
    map.current = m;
    setDiveMap(m);
    onMap?.(m);
    watchPlaneBadges(m);
    const popup = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 8 });

    m.on("load", async () => {
      geo.current = await countryShapes();
      m.addSource("countries", { type: "geojson", data: geo.current!, promoteId: "iso3" });
      m.addLayer({ id: "fill", type: "fill", source: "countries", paint: { "fill-color": cssVar("--no-data") } });
      // Our estimates (status I): hatching over the colour (lib/estimates.ts).
      const hatch = estimateHatchImage();
      if (hatch && !m.hasImage("est-hatch")) m.addImage("est-hatch", hatch, { pixelRatio: 2 });
      if (hatch) m.addLayer({ id: "fill-est", type: "fill", source: "countries", filter: ["==", ["get", "status"], "I"],
        paint: { "fill-pattern": "est-hatch" } });
      m.addLayer({
        id: "line", type: "line", source: "countries",
        paint: { "line-color": cssVar("--surface"), "line-width": 0.45 },
      });
      m.addLayer({
        id: "hover", type: "line", source: "countries",
        paint: {
          "line-color": cssVar("--ink"),
          "line-width": ["case", ["any", ["boolean", ["feature-state", "hover"], false], ["boolean", ["feature-state", "linked"], false]], 1.5, 0],
        },
      });
      m.addLayer({
        id: "selected", type: "line", source: "countries", filter: ["in", ["get", "iso3"], ["literal", []]],
        paint: { "line-color": cssVar("--ink"), "line-width": 2.2 },
      });
      if (map.current !== m) return; // removed while the shapes loaded
      let fineAsked = false;
      const wantFine = () => {
        if (fineAsked || m.getZoom() < FINE_FROM) return;
        fineAsked = true;
        countryShapesFine().then((g) => {
          if (map.current !== m) return;
          geo.current = g;
          setFineShapes(true);
        }).catch((e) => { fineAsked = false; console.warn("finer country outlines skipped", e); });
      };
      m.on("zoomend", wantFine);
      wantFine();
      onLoad.current.splice(0).forEach((f) => {
        try { f(); } catch (e) { console.warn("map update skipped", e); }
      });
    });
    // MapLibre only tracks window resizes; panels resize on their own.
    watchPortLand(m, () => layersOn.current);
    const ro = new ResizeObserver(() => m.resize());
    ro.observe(el.current);

    // The overlay feature under the pointer, if any (a few pixels' slack for thin lines and small dots).
    const overlayAt = (pt: maplibregl.Point) => {
      const ids = [...Object.keys(LAYER_STYLE), "points", "lines", "lines-dash", "marks", "news", "paths", "pathstops", "areas", "carto", ...OWN_HOVER].filter((k) => k !== "night") // the shade says nothing
        .map((k) => `ov-${k}`).filter((id) => m.getLayer(id));
      if (!ids.length) return null;
      if (m.getLayer(`ov-${CITY3D}-icon`)) ids.push(`ov-${CITY3D}-icon`);
      const f = m.queryRenderedFeatures([[pt.x - 4, pt.y - 4], [pt.x + 4, pt.y + 4]], { layers: ids })[0];
      if (f?.layer.id === `ov-${CITY3D}-icon`) return layerLabel(CITY3D, f.properties as Record<string, unknown>);
      if (f && ["ov-lines", "ov-lines-dash", "ov-marks", "ov-news", "ov-paths", "ov-pathstops", "ov-areas", "ov-carto", "ov-carto-fill", ...OWN_HOVER.map((k) => `ov-${k}`)].includes(f.layer.id)) return String((f.properties as { label?: string }).label || "") || null;
      return f ? layerLabel(f.layer.id.slice(3), f.properties as Record<string, unknown>) : null;
    };
    // The city dot under the pointer, if any: its city id.
    const cityAt = (pt: maplibregl.Point): string | null => {
      const ids = ["ov-points", "ov-major_cities", "ov-city_stress", "ov-towns"].filter((id) => m.getLayer(id));
      if (!ids.length) return null;
      const f = m.queryRenderedFeatures([[pt.x - 4, pt.y - 4], [pt.x + 4, pt.y + 4]], { layers: ids })[0];
      const id = f?.properties?.city;
      return typeof id === "string" ? id : null;
    };
    const cityName = (pt: maplibregl.Point): string | null => {
      const ids = ["ov-points", "ov-major_cities", "ov-city_stress", "ov-towns"].filter((id) => m.getLayer(id));
      const f = ids.length ? m.queryRenderedFeatures([[pt.x - 4, pt.y - 4], [pt.x + 4, pt.y + 4]], { layers: ids })[0] : undefined;
      return typeof f?.properties?.name === "string" ? f.properties.name : null;
    };
    // The cartogram circle under the pointer, if any: its country.
    const cartoAt = (pt: maplibregl.Point): string | null => {
      if (!m.getLayer("ov-carto")) return null;
      const iso = m.queryRenderedFeatures(pt, { layers: ["ov-carto"] })[0]?.properties?.iso3;
      return typeof iso === "string" ? iso : null;
    };
    let pending: ReturnType<typeof setTimeout> | undefined;
    // Measure distance (the ruler button): while it is on, clicks lay out the route instead.
    const measure = new MeasureTool(m, (pt) => {
      const ids = ["ov-points", "ov-major_cities", "ov-city_stress", "ov-towns"].filter((id) => m.getLayer(id));
      const f = ids.length ? m.queryRenderedFeatures([[pt.x - 4, pt.y - 4], [pt.x + 4, pt.y + 4]], { layers: ids })[0] : undefined;
      const g = f?.geometry;
      return g && g.type === "Point" ? { lng: g.coordinates[0], lat: g.coordinates[1], name: String(f.properties?.name ?? "") } : null;
    }, { reliefTiles: () => tileUrl("relief", { map_tiles: readSettings().map_tiles, night_year: readSettings().night_year }) });
    // Right-click a place: "What is here?" asks your local AI about its satellite picture (Ask the picture).
    let askPop: maplibregl.Popup | null = null;
    // "Then and now here" opens the Satellite page's before and after pictures of the place.
    m.on("contextmenu", (e) => {
      if (measure.on) return;
      e.preventDefault();
      askPop?.remove();
      const box = document.createElement("div");
      const zoom = Math.max(10, Math.min(15, Math.round(m.getZoom() + 2)));
      const at = e.lngLat.wrap();
      if (aiOn.current) {
        const btn = document.createElement("button");
        btn.className = "link small";
        btn.textContent = "What is here? Ask AI about the satellite picture";
        btn.onclick = () => { askPop?.remove(); void askHere(at.lng, at.lat, zoom); };
        box.appendChild(btn);
        box.appendChild(document.createElement("br"));
      }
      const then = document.createElement("a");
      then.className = "small";
      then.href = `/spotting?tab=thennow&lon=${at.lng.toFixed(5)}&lat=${at.lat.toFixed(5)}&z=${Math.max(12, Math.min(17, Math.round(m.getZoom() + 2)))}`;
      then.textContent = "Then and now: older pictures of this place";
      box.appendChild(then);
      // Satellite pictures of this spot: a card on this map with this week's public pictures, each opening full screen.
      const pics = document.createElement("button");
      pics.className = "link small";
      pics.textContent = "Satellite pictures of this spot (this week)";
      pics.onclick = () => { askPop?.remove(); setWatchAt({ lon: at.lng, lat: at.lat }); };
      box.appendChild(document.createElement("br"));
      box.appendChild(pics);
      // Satellite > Who watched here: the satellites that passed over this spot this week and the pictures they left.
      const watched = document.createElement("a");
      watched.className = "small";
      watched.href = `/spotting?tab=watched&lon=${at.lng.toFixed(4)}&lat=${at.lat.toFixed(4)}`;
      watched.textContent = "Who watched here? Every satellite pass";
      box.appendChild(document.createElement("br"));
      box.appendChild(watched);
      // Inside the city: the biggest city near here in 3D (suburbs, busy hours), opened at this spot.
      const dive = document.createElement("a");
      dive.className = "small";
      dive.href = "#";
      dive.textContent = "Inside the city here, in 3D";
      dive.onclick = (ev) => {
        ev.preventDefault();
        dive.textContent = "Finding the city…";
        void get<{ city: { city_id: string } | null }>("/cities/inside/near", { lat: at.lat.toFixed(4), lon: at.lng.toFixed(4), km: 40 }).then((r) => {
          if (!r.city) { dive.textContent = "No city of 50,000 people within 40 km"; return; }
          const view = [at.lng.toFixed(5), at.lat.toFixed(5), Math.max(m.getZoom(), 11).toFixed(2), m.getBearing().toFixed(0), m.getPitch().toFixed(0)].join(",");
          rememberBack();
          window.location.href = `${insideHref(r.city.city_id)}?from=${view}`;
        }).catch(() => { dive.textContent = "Could not find the city"; });
      };
      box.appendChild(document.createElement("br"));
      box.appendChild(dive);
      // The Query page, limited to 50 km around this point or to what the map shows now.
      const around = document.createElement("a");
      around.className = "small";
      around.href = queryHref({ ...EMPTY_QUERY, area: { kind: "circle", lon: +at.lng.toFixed(4), lat: +at.lat.toFixed(4), km: 50 } });
      around.textContent = "Query around here (50 km)";
      box.appendChild(document.createElement("br"));
      box.appendChild(around);
      // What the app holds inside a 50 km circle here (people, places, crops), on the Draw an area page.
      const inside = document.createElement("a");
      inside.className = "small";
      inside.href = `/area?a=${encodeURIComponent(JSON.stringify({ kind: "circle", lon: +at.lng.toFixed(4), lat: +at.lat.toFixed(4), km: 50 }))}`;
      inside.textContent = "What is inside here (50 km)";
      box.appendChild(document.createElement("br"));
      box.appendChild(inside);
      // Watch this spot, or leave a note on it (Mine > Notes; map layer Your notes): opened by the dialogs host.
      for (const [kind, text] of [["watch", "Watch around here (300 km)"], ["note", "Add a note here"]] as const) {
        const btn = document.createElement("button");
        btn.className = "link small";
        btn.textContent = text;
        btn.onclick = () => { askPop?.remove(); window.dispatchEvent(new CustomEvent("wm:place-dialog", { detail: { kind, lat: at.lat, lon: at.lng } })); };
        box.appendChild(document.createElement("br"));
        box.appendChild(btn);
      }
      const b = m.getBounds();
      if (b.getEast() - b.getWest() < 360) {
        const wrap = (x: number) => ((((x + 180) % 360) + 360) % 360) - 180;
        const view = document.createElement("a");
        view.className = "small";
        view.href = queryHref({ ...EMPTY_QUERY, area: { kind: "box", w: +wrap(b.getWest()).toFixed(3), e: +wrap(b.getEast()).toFixed(3),
          s: +Math.max(-90, b.getSouth()).toFixed(3), n: +Math.min(90, b.getNorth()).toFixed(3) } });
        view.textContent = "Query this map view";
        box.appendChild(document.createElement("br"));
        box.appendChild(view);
      }
      askPop = new maplibregl.Popup({ closeButton: true, offset: 6 }).setLngLat(e.lngLat).setDOMContent(box).addTo(m);
    });
    m.on("click", (e) => {
      if (measure.on) return;
      // A cartogram circle stands for its country, wherever it was nudged to (shift-click adds it to the selection).
      const cartoIso = cityAt(e.point) ? null : cartoAt(e.point);
      if (cartoIso) {
        const ev: PickEvent = { shift: e.originalEvent.shiftKey, double: false, lngLat: [e.lngLat.lng, e.lngLat.lat] };
        if (!dbl.current || ev.shift) { pick.current(cartoIso, ev); return; }
        clearTimeout(pending);
        pending = setTimeout(() => pick.current(cartoIso, ev), 250);
        return;
      }
      const clickable = Object.entries(LAYER_STYLE).filter(([, st]) => st.click).map(([k]) => `ov-${k}`).filter((id) => m.getLayer(id));
      if (clickable.length) {
        const f = m.queryRenderedFeatures([[e.point.x - 4, e.point.y - 4], [e.point.x + 4, e.point.y + 4]], { layers: clickable })[0];
        if (f) {
          const g = f.geometry;
          const at = g.type === "Point" ? { lng: g.coordinates[0], lat: g.coordinates[1] } : { lng: e.lngLat.lng, lat: e.lngLat.lat };
          featurePick.current(f.layer.id.slice(3), f.properties as Record<string, unknown>, at, e.originalEvent.ctrlKey || e.originalEvent.metaKey);
          return;
        }
      }
      // A dot of a counted layer (a hospital, port, power plant...): what it is and links to the layer's details.
      const dots = [...new Set([...DOT_DETAILS, ...HISTORY_LAYERS])].map((k) => `ov-${k}`).filter((id) => m.getLayer(id));
      if (dots.length) {
        const f = m.queryRenderedFeatures([[e.point.x - 4, e.point.y - 4], [e.point.x + 4, e.point.y + 4]], { layers: dots })[0];
        if (f) {
          const layer = f.layer.id.slice(3);
          const p = f.properties as Record<string, unknown>;
          if (layerPick.current?.(layer, p)) return;
          const g = f.geometry;
          const at = g.type === "Point" ? { lng: g.coordinates[0], lat: g.coordinates[1] } : { lng: e.lngLat.lng, lat: e.lngLat.lat };
          if (PORT_LAYERS.has(layer)) { setInfo({ layer, title: String(p.name ?? "Port"), port: { p, at } }); return; } // one card for every port layer
          if (layer === "airports") { setInfo({ layer, title: String(p.name ?? "Airport"), airportCard: { p, at } }); return; }
          setInfo({ layer, title: String(p.name ?? layerName(layer)), lines: hoverLines(layerLabel(layer, p)).slice(1),
            links: DOT_DETAILS.has(layer) ? detailLinks(layer, p) : [],
            history: HISTORY_LAYERS.has(layer) ? { p, at } : undefined, // airports: a chart of their history
            dot: DOT_DETAILS.has(layer) ? { at, name: typeof p.name === "string" ? p.name : undefined, built: p.year ?? p.commissioning_year,
              when: typeof p.date === "string" ? p.date : undefined, size: typeof p.mag === "number" ? p.mag : undefined } : undefined });
          return;
        }
      }
      if (m.getLayer("ov-news")) {
        const f = m.queryRenderedFeatures([[e.point.x - 4, e.point.y - 4], [e.point.x + 4, e.point.y + 4]], { layers: ["ov-news"] })[0];
        if (f && markPick.current && typeof f.properties?.key === "string" && markPick.current(f.properties.key) !== false) return;
      }
      if (m.getLayer("ov-marks")) {
        const f = m.queryRenderedFeatures([[e.point.x - 4, e.point.y - 4], [e.point.x + 4, e.point.y + 4]], { layers: ["ov-marks"] })[0];
        if (f && markPick.current && typeof f.properties?.key === "string") {
          const did = markPick.current(f.properties.key);
          if (did === "only") takeClick(e);
          if (did !== false) return;
        }
        const href = f?.properties?.href;
        if (typeof href === "string" && href) {
          if (/^https?:/.test(href)) window.open(href, "_blank", "noopener");
          else window.location.assign(href);
          return;
        }
      }
      // OpenHistoricalMap's names and lines (history maps): their own card, not the state under them.
      if (ohmClickAt(m, e.point, e.lngLat)) return;
      // Peoples, old trade routes: their own cards too.
      if (ownClickAt(m, e)) return;
      if (m.getLayer("ov-areas") && areaPick.current) {
        const f = m.queryRenderedFeatures(e.point, { layers: ["ov-areas"] })[0];
        const key = f?.properties?.key;
        if (typeof key === "string" && key) { areaPick.current(key); return; }
      }
      const id = cityAt(e.point);
      if (!id) {
        // A city's edge (Cities you can open in 3D): straight into its 3D view.
        const inside = pointPick.current || e.originalEvent.shiftKey ? null : city3dAt(m, e.point);
        if (inside) { rememberBack(); window.location.assign(city3dHref(m, inside, e.lngLat.wrap())); return; }
        if (pointPick.current && !e.originalEvent.shiftKey) { const w = e.lngLat.wrap(); pointPick.current([w.lng, w.lat]); }
        return;
      }
      if (cityPick.current) cityPick.current(id);
      else if (readSettings().map_city_card !== false) { drawJourney.current(null); setInfo({ layer: "city", title: cityName(e.point) ?? "City", city: id }); }
      else window.location.assign(`/city/${encodeURIComponent(id)}`);
    });
    let onOverlay = false;
    m.on("mousemove", (e) => {
      const label = overlayAt(e.point);
      const inside = city3dAt(m, e.point);
      markCity3d(m, inside?.id ?? null);
      if (inside) m.getCanvas().style.cursor = "pointer";
      if (label) {
        onOverlay = true;
        popup.setLngLat(e.lngLat).setHTML(label).addTo(m);
      } else if (onOverlay) {
        onOverlay = false;
        if (!m.queryRenderedFeatures(e.point, { layers: ["fill"] }).length) popup.remove();
      }
    });

    let hovered: string | number | undefined;
    m.on("mousemove", "fill", (e) => {
      const f = e.features?.[0];
      if (!f || overlayAt(e.point)) { if (f && cityAt(e.point)) m.getCanvas().style.cursor = "pointer"; return; }
      if (f.id !== hovered) hover.current?.(f.id === undefined ? null : String(f.id));
      if (hovered !== undefined) m.setFeatureState({ source: "countries", id: hovered }, { hover: false });
      hovered = f.id;
      if (hovered !== undefined) m.setFeatureState({ source: "countries", id: hovered }, { hover: true });
      m.getCanvas().style.cursor = "pointer";
      const p = f.properties as { name: string; iso3: string; value?: number; status?: string; label?: string };
      const sp = sparkRef.current;
      const line = sp && sp.rows[p.iso3] ? sparklineSvg(sp.years, sp.rows[p.iso3], sp.upTo, cssVar("--series-1")) : "";
      popup.setLngLat(e.lngLat)
        .setHTML(`<b>${p.name}</b><br/>${p.status === "I" ? "≈ " : ""}${p.label ?? "no data"}${p.status === "P" ? " (projection)" : ""}${p.status === "I" ? ` ${EST_TAG}` : ""}${line}`
          + (outlineText.current.get(p.iso3) ? `<br/>${outlineText.current.get(p.iso3)}` : ""))
        .addTo(m);
    });
    m.on("mouseleave", "fill", () => {
      if (hovered !== undefined) m.setFeatureState({ source: "countries", id: hovered }, { hover: false });
      hovered = undefined;
      hover.current?.(null);
      m.getCanvas().style.cursor = "";
      popup.remove();
    });
    m.on("click", "fill", (e) => {
      if (measure.on || ownClickTook(e)) return;
      const iso = e.features?.[0]?.properties?.iso3;
      if (!iso || cityAt(e.point) || cartoAt(e.point) || (!e.originalEvent.shiftKey && city3dAt(m, e.point))) return;
      if (pointPick.current && !e.originalEvent.shiftKey) return; // the place's weather instead (click handler above)
      const ev: PickEvent = { shift: e.originalEvent.shiftKey, double: false, lngLat: [e.lngLat.lng, e.lngLat.lat] };
      if (!dbl.current || ev.shift) return pick.current(iso, ev);
      clearTimeout(pending);
      pending = setTimeout(() => pick.current(iso, ev), 250);
    });
    m.on("dblclick", (e) => {
      if (measure.on || !dbl.current) return;
      const iso = cityAt(e.point) ? null : cartoAt(e.point);
      if (!iso) return;
      clearTimeout(pending);
      e.preventDefault();
      pick.current(iso, { shift: false, double: true, lngLat: [e.lngLat.lng, e.lngLat.lat] });
    });
    m.on("dblclick", "fill", (e) => {
      if (measure.on || cartoAt(e.point)) return;
      const iso = e.features?.[0]?.properties?.iso3;
      if (!iso || !dbl.current) return;
      clearTimeout(pending);
      e.preventDefault(); // no zoom: the double click opens a popup instead
      pick.current(iso, { shift: false, double: true, lngLat: [e.lngLat.lng, e.lngLat.lat] });
    });
    return () => {
      clearTimeout(pending);
      ro.disconnect();
      onMap?.(null);
      setDiveMap(null);
      // Work queued for this map must not run on the next one (React mounts twice in development).
      onLoad.current = [];
      if (map.current === m) map.current = null;
      m.remove();
    };
  }, []);

  // Settings arrive after the map is made: open on the chosen centre (unless the map fits its own points).
  const firstCentre = useRef(mapCentre);
  useEffect(() => {
    const m = map.current;
    if (!m || fitPoints || mapCentre === firstCentre.current) return; // the map was made with this centre
    firstCentre.current = mapCentre;
    if (ownView) return; // the page has already put the camera where it wants it
    m.fitBounds(mapCentre === "atlantic" ? [[-170, -56], [180, 78]] : [[10, -56], [360, 78]], { duration: 0 });
  }, [mapCentre, fitPoints]); // eslint-disable-line react-hooks/exhaustive-deps

  // Popups: each overlay gets a MapLibre marker whose element React draws into.
  const [els, setEls] = useState<Map<string, HTMLDivElement>>(new Map());
  const markers = useRef(new Map<string, maplibregl.Marker>());
  const fitBound = useRef<maplibregl.Map | null>(null);
  const overlayKey = overlays.map((o) => `${o.key}@${o.lng.toFixed(3)},${o.lat.toFixed(3)}~${o.shift ?? 0}`).join("|");
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    // In a short map panel a card would run off the edge, hiding its buttons: keep each card
    // inside the map (it scrolls) as the map moves. Bound once per map.
    if (fitBound.current !== m) {
      const fit = () => markers.current.forEach((mk) => fitOverlay(m, mk));
      m.on("move", fit);
      m.on("resize", fit);
      fitBound.current = m;
    }
    const want = new Map(overlays.map((o) => [o.key, o]));
    let changed = false;
    for (const [key, mk] of markers.current) {
      if (!want.has(key)) { mk.remove(); markers.current.delete(key); changed = true; }
    }
    for (const o of overlays) {
      const have = markers.current.get(o.key);
      // A card whose step-aside changed (another card for the country closed) is placed again,
      // or it would keep its old offset and a new card could land right on top of it.
      if (have && have.getElement().dataset.shift === String(o.shift ?? 0)) { have.setLngLat([o.lng, o.lat]); continue; }
      if (have) { have.remove(); markers.current.delete(o.key); changed = true; }
      const el = document.createElement("div");
      el.className = "map-overlay";
      // Keep clicks, drags and scrolling inside the popup away from the map.
      for (const t of ["mousedown", "pointerdown", "click", "dblclick", "wheel", "touchstart"]) el.addEventListener(t, (e) => e.stopPropagation());
      // Open towards the middle of the map, so the card is not cut off at an edge.
      const pt = m.project([o.lng, o.lat]);
      const box = m.getContainer();
      const v = pt.y < box.clientHeight / 2 ? "top" : "bottom";
      const h = pt.x < box.clientWidth / 3 ? "-left" : pt.x > (box.clientWidth * 2) / 3 ? "-right" : "";
      const anchor = `${v}${h}` as maplibregl.PositionAnchor;
      // A second card for the same country (another dataset) steps aside so both stay in sight.
      const shift = o.shift ?? 0;
      const dx = (h === "-right" ? -1 : 1) * shift * 18, dy = (v === "top" ? 1 : -1) * shift * 30;
      const mk = new maplibregl.Marker({ element: el, anchor, offset: [dx, (v === "top" ? 6 : -6) + dy] }).setLngLat([o.lng, o.lat]).addTo(m);
      el.dataset.v = v;
      el.dataset.dy = String(Math.abs(dy));
      el.dataset.shift = String(shift);
      markers.current.set(o.key, mk);
      fitOverlay(m, mk);
      changed = true;
    }
    if (changed) setEls(new Map([...markers.current].map(([k, mk]) => [k, mk.getElement() as HTMLDivElement])));
  }, [overlayKey]);

  useEffect(() => () => { markers.current.forEach((mk) => mk.remove()); markers.current.clear(); }, []);

  useEffect(() => {
    const m = map.current;
    if (!m) return;
    const apply = () => {
      if (!geo.current || !m.getSource("countries")) return;
      const base = useReach && reachGeo.current ? reachGeo.current : geo.current;
      const data: GeoJSON.FeatureCollection = {
        ...base,
        features: base.features.map((f) => {
          const v = byIso.get(f.properties?.iso3);
          const props = { ...f.properties } as Record<string, unknown>;
          if (v) {
            props.value = v.value;
            props.status = v.status;
            props.label = v.text ?? formatValue(v.value, unit, decimals);
          }
          return { ...f, properties: props };
        }),
      };
      (m.getSource("countries") as GeoJSONSource).setData(data);
      m.setPaintProperty("fill", "fill-color", colorExpression(scale, styleLand(styleRef.current, noDataColour(globeLook)), shownFocus));
      setReaching(m, useReach && !!reachGeo.current);
    };
    if (m.getSource("countries")) apply();
    else onLoad.current.push(apply);
  }, [byIso, scale, unit, decimals, fineShapes, useReach, globeKey, mapStyle]); // eslint-disable-line react-hooks/exhaustive-deps
  // Reaching coasts only where the detail's water can cut them: map detail on, no picture or
  // map style under the colours (a picture hides that water), and once the finer outlines are in.
  const reachWanted = fineShapes && detailShown !== "plain" && look.map_look === "plain" && !mapStyle;
  useEffect(() => {
    if (!reachWanted) { setUseReach(false); return; }
    let live = true;
    countryShapesReach().then((g) => {
      if (!live) return;
      reachGeo.current = g;
      setUseReach(!!g);
    }).catch((e) => { console.warn("reaching coasts skipped", e); });
    return () => { live = false; };
  }, [reachWanted]);
  // Bands picked or hovered in the key: only the colours change.
  useEffect(() => {
    const m = map.current;
    if (m?.getLayer("fill")) m.setPaintProperty("fill", "fill-color", colorExpression(scale, styleLand(styleRef.current, noDataColour(globeLook)), shownFocus));
  }, [focusKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // Country outlines on or off (off on the plain world map; the base map's own borders stay).
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    const apply = () => { if (m.getLayer("line")) m.setLayoutProperty("line", "visibility", borders ? "visible" : "none"); };
    if (m.getLayer("line")) apply();
    else onLoad.current.push(apply);
  }, [borders]);

  // Flat or globe, with the globe's space look and grid lines.
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    globeShow.current?.(globeLook.globe);
    const apply = () => {
      try { applyGlobe(m, globeLook, { fit: true, flatBounds: mapCentre === "atlantic" ? [[-170, -56], [180, 78]] : [[10, -56], [360, 78]] }); } catch (e) { console.warn("globe view skipped", e); }
    };
    if (m.getLayer("line")) apply();
    else onLoad.current.push(apply);
  }, [globeKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // The deepest zoom: whichever of the map detail and the picture under the colours goes further.
  // Only ever set here, so switching one (say street detail to Countries only on a satellite
  // view) keeps the other's reach and never moves the camera.
  const detailMax = useRef(maxZoomFor());
  const zoomToRef = useRef(zoomTo);
  zoomToRef.current = zoomTo;
  const setZoomCap = (m: maplibregl.Map) => m.setMaxZoom(Math.max(detailMax.current, lookMaxZoom(look), zoomToRef.current));
  useEffect(() => { if (map.current) setZoomCap(map.current); }, [zoomTo]); // eslint-disable-line react-hooks/exhaustive-deps

  // Map detail under the colours (Settings > Map): online tiles, the local map files, or none.
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    let gone = false;
    setDetailNote(null);
    const apply = async () => {
      if (detailTry) await onlineReachable(true); // "Try again": ask OpenFreeMap afresh
      if (gone || map.current !== m) return;
      try {
        const got = await addDetail(m, baseMap);
        if (gone || map.current !== m) return;
        raiseCity3d(m);
        const files = got.shown === "local" ? await baseMapStatus().then((st) => st.files.length).catch(() => 0) : 0;
        detailMax.current = maxZoomFor(got.shown, files);
        setDetailShown(got.shown);
        setZoomCap(m);
        setDetailNote(got.note);
        sites();
      } catch (e) { console.warn("map detail skipped", e); }
    };
    if (m.getSource("countries")) apply();
    else onLoad.current.push(apply);
    return () => { gone = true; setDetailShown("plain"); if (map.current === m && m.getLayer("fill")) removeDetail(m); };
  }, [baseMap, detailTry]); // eslint-disable-line react-hooks/exhaustive-deps

  // Relief, satellite or night lights under the colours (Settings > Maps, or the Layers panel's Background).
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    const apply = () => {
      try { addLook(m, look); } catch (e) { console.warn("map background skipped", e); }
      setZoomCap(m);
    };
    if (m.getSource("countries")) apply();
    else onLoad.current.push(apply);
    return () => { if (map.current === m && m.getLayer("fill")) removeLook(m); };
  }, [lookKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // The map style (Deep Water, Signal) over the look and the globe: sea, land, lines and labels.
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    const apply = () => {
      try {
        applyMapStyle(m, mapStyle, look, look.map_look !== "plain");
        if (!mapStyle) m.setPaintProperty("line", "line-color", globeLook.globe && globeLook.space ? SPACE.border : cssVar("--surface"));
        m.setPaintProperty("fill", "fill-color", colorExpression(scale, styleLand(mapStyle, noDataColour(globeLook)), shownFocus));
      } catch (e) { console.warn("map style skipped", e); }
    };
    if (m.getLayer("line")) apply();
    else onLoad.current.push(apply);
  }, [mapStyle, lookKey, globeKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // Picture tiles under the countries, and outlined boxes over them.
  const rasterList = raster ? (Array.isArray(raster) ? raster : [raster]) : [];
  // A change of opacity alone keeps the layer and its tiles (the "How solid" sliders), see below.
  const rasterId = (r: RasterTiles) => `wm-raster-${hashKey(`${r.tiles}|${r.over ? 1 : 0}`)}`;
  const rasterKey = rasterList.map((r) => `${r.tiles}|${r.over ? 1 : 0}`).join(",");
  const fadeKey = rasterList.map((r) => r.opacity ?? "").join(",");
  const boxesKey = JSON.stringify(boxes);
  const rasterDrop = useRef<(() => void) | null>(null);
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    const apply = () => {
      // Pictures already on the map stay; new ones are added; ones no longer wanted go once the new
      // ones have drawn (or after 3 seconds), so stepping through forecast hours doesn't flash.
      rasterDrop.current?.(); // the last change's leftovers go now
      const want = rasterList.map((r) => ({ r, id: rasterId(r) }));
      const keep = new Set(want.map((w) => w.id));
      const fresh: string[] = [];
      for (const { r, id } of want) {
        if (m.getSource(id)) continue;
        if (r.contours) {
          m.addSource(id, { type: "vector", tiles: [r.tiles], maxzoom: r.maxzoom ?? DEPTH_LINE_MAXZOOM, attribution: r.attribution });
          for (const l of depthLineLayers(id, id, r.opacity ?? 0.8)) m.addLayer(l, r.over && m.getLayer("line") ? "line" : "fill");
          fresh.push(id);
          continue;
        }
        m.addSource(id, { type: "raster", tiles: [r.tiles], tileSize: 256, maxzoom: r.maxzoom ?? 7, ...(r.minzoom ? { minzoom: r.minzoom } : {}), attribution: r.attribution });
        m.addLayer({ id, type: "raster", source: id, paint: { "raster-opacity": r.opacity ?? 0.95, "raster-fade-duration": 0 } },
          r.over && m.getLayer("line") ? "line" : "fill");
        fresh.push(id);
      }
      for (const { r, id } of want) { // in the order given
        m.moveLayer(id, r.over && m.getLayer("line") ? "line" : "fill");
        if (m.getLayer(`${id}-label`)) m.moveLayer(`${id}-label`, r.over && m.getLayer("line") ? "line" : "fill");
      }
      const stale = Object.keys(m.getStyle().sources ?? {}).filter((id) => id.startsWith("wm-raster") && !keep.has(id));
      const drop = () => {
        m.off("sourcedata", check);
        clearTimeout(timer);
        if (rasterDrop.current === drop) rasterDrop.current = null;
        try {
          for (const id of stale) {
            if (m.getLayer(`${id}-label`)) m.removeLayer(`${id}-label`);
            if (m.getLayer(id)) m.removeLayer(id);
            if (m.getSource(id)) m.removeSource(id);
          }
        } catch { /* the map was closed meanwhile */ }
      };
      const check = () => { if (fresh.every((id) => !m.getSource(id) || m.isSourceLoaded(id))) drop(); };
      const timer = setTimeout(drop, fresh.length ? 3000 : 0);
      rasterDrop.current = drop;
      if (fresh.length) m.on("sourcedata", check);
      for (const id of ["boxes-line", "boxes-label"]) if (m.getLayer(id)) m.removeLayer(id);
      if (m.getSource("boxes")) m.removeSource("boxes");
      if (boxes.length) {
        m.addSource("boxes", { type: "geojson", data: { type: "FeatureCollection", features: boxes.map((b) => ({
          type: "Feature", properties: { name: b.name },
          geometry: { type: "Polygon", coordinates: [[[b.west, b.south], [b.east, b.south], [b.east, b.north], [b.west, b.north], [b.west, b.south]]] } })) } });
        m.addLayer({ id: "boxes-line", type: "line", source: "boxes", paint: { "line-color": cssVar("--ink"), "line-width": 1.5, "line-dasharray": [3, 2] } });
        m.addLayer({ id: "boxes-label", type: "symbol", source: "boxes", layout: { "text-field": ["get", "name"], "text-font": LABEL_FONT, "text-size": 11, "text-anchor": "bottom", "text-offset": [0, -1] },
          paint: { "text-color": cssVar("--ink"), "text-halo-color": cssVar("--surface"), "text-halo-width": 1.5 } });
      }
    };
    if (m.getSource("countries")) apply();
    else onLoad.current.push(apply);
  }, [rasterKey, boxesKey]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    for (const r of rasterList) {
      const id = rasterId(r);
      if (!m.getLayer(id)) continue;
      if (r.contours) {
        m.setPaintProperty(id, "line-opacity", r.opacity ?? 0.8);
        if (m.getLayer(`${id}-label`)) m.setPaintProperty(`${id}-label`, "text-opacity", r.opacity ?? 0.8);
      } else m.setPaintProperty(id, "raster-opacity", r.opacity ?? 0.95);
    }
  }, [fadeKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // Filters on overlays (kept for layers still loading).
  const filters = useRef<Record<string, unknown[] | null>>({});
  const fuelF = fuelFilter(fuels);
  const metalF = metalFilter(metals);
  const filterKey = JSON.stringify(layerFilter ?? {}) + JSON.stringify(fuelF) + JSON.stringify(metalF);
  useEffect(() => {
    // The fuels picked in the key go with any filter the page gives the power plant layers.
    const both = (a: unknown[] | null | undefined) => (a && fuelF ? ["all", a, fuelF] : a ?? fuelF);
    filters.current = { ...(layerFilter ?? {}) };
    for (const id of ["power_plants", "power_sites"]) {
      const f = both(layerFilter?.[id]);
      if (f) filters.current[id] = f;
      else delete filters.current[id];
    }
    // The metals picked in the key go with any filter the page gives the Big mines layer.
    const mf = layerFilter?.big_mines && metalF ? ["all", layerFilter.big_mines, metalF] : layerFilter?.big_mines ?? metalF;
    if (mf) filters.current.big_mines = mf;
    else delete filters.current.big_mines;
    const m = map.current;
    if (!m) return;
    for (const id of ["power_plants", "power_sites", "big_mines"]) if (!filters.current[id] && m.getLayer(`ov-${id}`)) setLayerFilter(m, `ov-${id}`, null);
    for (const [id, f] of Object.entries(filters.current)) {
      if (m.getLayer(`ov-${id}`)) setLayerFilter(m, `ov-${id}`, f);
    }
    for (const id of Object.keys(SPIKES)) if (m.getLayer(`sp-${id}`)) spikeSync.current(id); // spikes for only the points shown
  }, [filterKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // The year historic places are shown for (World in year), as the map style's global state.
  // Places with no known building year come too in a past year only when Settings asks (history_map_undated).
  const yearState = useRef(historyYear);
  yearState.current = historyYear;
  const undated = !!settings.history_map_undated;
  const undatedState = useRef(undated);
  undatedState.current = undated;
  useEffect(() => {
    const m = map.current;
    if (!m || !m.getStyle()) return;
    m.setGlobalStateProperty("year", historyYear ?? null);
    m.setGlobalStateProperty("undated", undated);
  }, [historyYear, undated]);

  // Overlays: add the ones asked for (fetched once per page), remove the rest. Window layers
  // are asked for again when the view stops moving; live ones also every so often.
  const layersKey = layers.join(",");
  const dynamic = useRef<Record<string, () => void>>({}); // id -> stop following the view
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    let live = true;
    const addLayer = (id: string, lid: string) => {
      const style = LAYER_STYLE[id];
      // Areas go just over the country colours; lines under the dots; all under the hover and selection outlines.
      const before = style.fill ? "line" : style.dot ? "hover"
        : (["ov-volcanoes", "ov-earthquakes", "ov-major_cities", "ov-city_stress", "ov-points"].find((x) => m.getLayer(x)) ?? "hover");
      if (style.symbol) {
        ensureMapIcons(m);
        m.addLayer(layerSpec(id, lid), before);
        if (id === "live_planes") planeBadges(m);
        const f = filters.current[id];
        if (f) setLayerFilter(m, lid, f);
        return;
      }
      if (style.filter) { m.setGlobalStateProperty("year", yearState.current ?? null); m.setGlobalStateProperty("undated", undatedState.current); }
      m.addLayer(layerSpec(id, lid), before);
      const f = filters.current[id];
      if (f) m.setFilter(lid, f as maplibregl.FilterSpecification);
      if (PLACE_LOOK[id]) applyPlaceLook(m, id, lid, style.paint() as Record<string, unknown>, placeOpts());
      // Time zones: each one's offset written on it ("+13", "DST" under it while on daylight saving).
      if (id === "routes_airports") { // the picked airport's destinations: name and flights a day
        m.addLayer({ id: `${lid}-badge`, type: "symbol", source: lid, filter: ["has", "label"],
          layout: { "text-field": ["get", "label"], "text-font": LABEL_FONT, "text-size": 11, "text-offset": [0.6, -0.6], "text-anchor": "bottom-left",
            "text-optional": true, "symbol-sort-key": ["-", 0, ["coalesce", ["get", "to_focus"], 0]] },
          paint: { "text-color": cssVar("--ink"), "text-halo-color": cssVar("--surface"), "text-halo-width": 1.4 } }, "hover");
      }
      if (id === CITY3D) addCity3d(m);
      // Undersea features: ridges' and trenches' lines and seamounts' outlines under the dots, and the names beside them.
      if (id === "undersea_features") {
        m.addLayer({ id: `${lid}-shape`, type: "line", source: lid, filter: ["!=", ["geometry-type"], "Point"],
          layout: { "line-cap": "round", "line-join": "round" },
          paint: { "line-color": ["match", ["get", "kind"], ["trench", "trough", "deep", "canyon", "canyons", "valley", "channel", "seachannel"], "#1864ab", "#6741d9"],
            "line-width": ["interpolate", ["linear"], ["zoom"], 1, 1, 6, 2], "line-opacity": 0.75 } }, lid);
        m.addLayer({ id: `${lid}-badge`, type: "symbol", source: lid, filter: ["==", ["geometry-type"], "Point"],
          layout: { "text-field": ["get", "name"], "text-font": LABEL_FONT, "text-size": ["match", ["get", "rank"], 1, 12, 10.5],
            "text-offset": [0, 0.7], "text-anchor": "top", "text-optional": true, "symbol-sort-key": ["get", "rank"] },
          paint: { "text-color": "#3b2a8a", "text-halo-color": "#ffffff", "text-halo-width": 1.4 } }, "hover");
      }
      // Arctic routes: their names along the line.
      if (id === "arctic_routes") {
        m.addLayer({ id: `${lid}-badge`, type: "symbol", source: lid,
          layout: { "text-field": ["get", "name"], "text-font": LABEL_FONT, "text-size": 11, "symbol-placement": "line", "text-offset": [0, -0.8] },
          paint: { "text-color": "#1d6b7a", "text-halo-color": cssVar("--surface"), "text-halo-width": 1.4 } }, "hover");
      }
      // Sea ice: the 1981-2010 middle edge for the month, dashed, over the ice.
      if (id === "sea_ice") {
        m.addLayer({ id: `${lid}-shape`, type: "line", source: lid, filter: ["==", ["get", "kind"], "median"],
          paint: { "line-color": "#d9480f", "line-width": ["interpolate", ["linear"], ["zoom"], 0, 1, 5, 2], "line-dasharray": [2, 1.5], "line-opacity": 0.9 } }, "hover");
      }
      // Borders of the time: each state's name at its middle (today's outlines are hidden meanwhile).
      if (id === "borders_then") {
        m.addLayer({ id: `${lid}-badge`, type: "symbol", source: lid, filter: ["==", ["geometry-type"], "Point"],
          layout: { "text-field": ["get", "name"], "text-font": LABEL_FONT, "text-size": ["interpolate", ["linear"], ["zoom"], 1, 9, 5, 12],
            "text-max-width": 7, "text-optional": true, "text-padding": 4 },
          paint: { "text-color": "#5a4426", "text-halo-color": cssVar("--surface"), "text-halo-width": 1.3, "text-opacity": 0.85 } }, "hover");
      }
      // Natural Earth extras: names of areas at the label points the API adds, disputed border lines dashed,
      // peaks' names and heights, and the lines of latitude named along them.
      const neName = NE_NAME_COLOUR[id];
      if (neName) {
        m.addLayer({ id: `${lid}-badge`, type: "symbol", source: lid, filter: ["==", ["get", "at_label"], true],
          layout: { "text-field": ["get", "name"], "text-font": LABEL_FONT, "text-size": ["match", ["get", "rank"], 1, 12, 2, 11, 10.5],
            "text-max-width": 8, "text-optional": true, "text-padding": 3, "symbol-sort-key": ["get", "rank"] },
          paint: { "text-color": neName, "text-halo-color": cssVar("--surface"), "text-halo-width": 1.3 } }, "hover");
      }
      if (id === "ne_disputed") {
        m.addLayer({ id: `${lid}-shape`, type: "line", source: lid, filter: ["==", ["geometry-type"], "LineString"],
          layout: { "line-cap": "round" },
          paint: { "line-color": "#c92a2a", "line-width": ["interpolate", ["linear"], ["zoom"], 1, 1, 6, 2], "line-dasharray": [2, 1.5], "line-opacity": 0.9 } }, "hover");
      }
      if (id === "ne_peaks") {
        m.addLayer({ id: `${lid}-badge`, type: "symbol", source: lid,
          layout: { "text-field": ["case", ["has", "elevation"], ["concat", ["get", "name"], "\n", ["to-string", ["get", "elevation"]], " m"], ["get", "name"]],
            "text-font": LABEL_FONT, "text-size": 10.5, "text-offset": [0, 0.6], "text-anchor": "top", "text-optional": true,
            "symbol-sort-key": ["-", 0, ["coalesce", ["get", "elevation"], 0]] },
          paint: { "text-color": "#3d2b14", "text-halo-color": cssVar("--surface"), "text-halo-width": 1.3 } }, "hover");
      }
      if (id === "ne_lat_lines") {
        m.addLayer({ id: `${lid}-badge`, type: "symbol", source: lid,
          layout: { "text-field": ["get", "name"], "text-font": LABEL_FONT, "text-size": 10.5, "symbol-placement": "line", "symbol-spacing": 600, "text-offset": [0, -0.7] },
          paint: { "text-color": "#3a6f94", "text-halo-color": cssVar("--surface"), "text-halo-width": 1.3 } }, "hover");
      }
      if (id === "timezones") {
        m.addLayer({ id: `${lid}-badge`, type: "symbol", source: lid,
          layout: { "text-field": ["get", "label"], "text-font": LABEL_FONT, "text-size": ["interpolate", ["linear"], ["zoom"], 1, 10, 5, 13],
            "text-padding": 6, "symbol-placement": "point" },
          paint: { "text-color": cssVar("--ink"), "text-halo-color": cssVar("--surface"), "text-halo-width": 1.4, "text-opacity": 0.85 } }, "hover");
      }
    };
    const follow = (id: string, lid: string) => {
      const style = LAYER_STYLE[id];
      let timer: ReturnType<typeof setTimeout> | null = null;
      let asked = 0;
      // The question in flight: a newer view drops it (so stacked-up questions don't hold the
      // browser's few connections to the server), and one with no answer in WAIT_S is given up,
      // said on the badge and asked again at the next turn, instead of 'updating…' for ever.
      let ctl: AbortController | null = null;
      const isLive = style.fetch === "live";
      // Live layers only. Shorter than the time between asks, and the timed ask skips while one is
      // still within it: before, the next timed ask dropped the hung one before its give-up ran, so
      // a slow server left the chip on 'updating…' for ever with no error.
      const WAIT_S = Math.min(45, Math.max(20, style.every ?? 60));
      let startedAt = 0; // when the question in flight was asked (0: none)
      let lastOk = 0;
      let fails = 0; // failures in a row: asked again after 10, 20, 40 s ... (never later than the usual turn)
      let again: ReturnType<typeof setTimeout> | null = null;
      const retryLater = () => {
        if (!isLive || !live) return;
        fails += 1;
        if (again) clearTimeout(again);
        const wait = Math.min(style.every ?? 60, 10 * 2 ** (fails - 1));
        again = setTimeout(() => { again = null; if (!document.hidden) load(); }, wait * 1000);
      };
      // Ships and planes: the positions this browser last had, drawn faded at once while the
      // server's first answer is on its way, and kept beside answers still filling in (updating).
      const cacheable = () => !!LIVE_CACHE_MAX_AGE_MS[id] && !shipsAtQuery() && !(id === "live_ships" && shipsTooBigQuery());
      let last: GeoJSON.Feature[] | null = null;
      if (cacheable()) {
        readLast(id).then((got) => {
          if (!live || !got || lastOk || !cacheable()) return; // a live answer came first
          last = got.features;
          (m.getSource(lid) as GeoJSONSource | undefined)?.setData({ type: "FeatureCollection", features: got.features });
          ovData.current[id] = { type: "FeatureCollection", features: got.features };
          spikeSync.current(id);
          hexSync.current(id);
          const mins = Math.max(1, Math.round((Date.now() - got.at) / 60_000));
          setNotes((cur) => ({ ...cur, [id]: `${LAYER_STYLE[id].legend}: showing ${got.features.length.toLocaleString()} last known (from ${mins} min ago, faded) while the live positions load` }));
        });
      }
      const load = () => {
        const b = m.getBounds();
        const n = ++asked;
        ctl?.abort();
        if (again) { clearTimeout(again); again = null; }
        const c = new AbortController();
        ctl = c;
        startedAt = Date.now();
        let late = false;
        const giveUp = isLive ? setTimeout(() => { late = true; c.abort(); }, WAIT_S * 1000) : undefined;
        if (isLive) setLiveState((cur) => ({ ...cur, [id]: { ...cur[id], loading: true, since: Date.now(), every: style.every ?? 60 } }));
        // A big dot layer zoomed out to the world and drawn as dots needs only its biggest few thousand (the 20,000
        // the server sends otherwise are for hexagons, which count them)
        const hx = hexRef.current;
        const asDots = (hx.by[id] ?? (NO_HEX.has(id) ? "off" : hx.all)) === "off";
        const cap = bigNow.has(id) && m.getZoom() <= 3 && asDots ? bigCaps.world : undefined;
        windowData(id, { west: b.getWest(), south: b.getSouth(), east: b.getEast(), north: b.getNorth() }, m.getZoom(), c.signal, cap).then((fc) => {
          if (!live || n !== asked) return;
          startedAt = 0; lastOk = Date.now(); fails = 0;
          if (style.timed && fc.loaded === false && id === "conflict_events") fc.note = "none loaded yet: a refresh fetches UCDP and ACLED";
          const asOf = id === "port_pressure" ? (fc.features[0]?.properties as { from?: string; as_of?: string } | undefined) : undefined;
          const updating = Boolean((fc as { updating?: boolean }).updating);
          if (LIVE_CACHE_MAX_AGE_MS[id]) {
            if (!cacheable() || !updating) last = null; // the live answer is complete: the faded copies go
            if (cacheable() && !updating) saveLast(id, fc);
            if (last) fc = withLast(fc, last) as typeof fc;
          }
          (m.getSource(lid) as GeoJSONSource | undefined)?.setData(PLACE_LOOK[id] ? withLatScale(fc) : fc);
          ovData.current[id] = fc;
          spikeSync.current(id);
          hexSync.current(id);
          speedLayerData(id, fc.features.length); // timed for the Speed page: the first answer after ticking
          m.once("idle", () => speedLayerDone(id));
          // The server is still reading part of the data (camera lists): ask again shortly.
          const retry = Number((fc as { retry_in?: number }).retry_in);
          if (retry > 0) { if (timer) clearTimeout(timer); timer = setTimeout(load, retry * 1000); }
          if (isLive) setLiveState((cur) => ({ ...cur, [id]: { loading: updating, since: updating ? Date.now() : undefined, at: Date.now(), count: fc.features.length, every: style.every ?? 60,
            error: fc.error ? String(fc.error) : !fc.features.length && fc.note ? String(fc.note) : undefined } }));
          const legend = LAYER_STYLE[id].legend;
          const note = fc.error ? `${legend}: ${fc.error}`
            : style.fetch === "live" ? `${legend}: ${fc.features.length.toLocaleString()} in view${fc.thinned ? ` (${fc.thinned.toLocaleString()} more close together left out while zoomed out: zoom in to see them, or Settings > Transport)` : ""}${!fc.features.length && fc.note ? ` (${fc.note})` : coverageNote(fc)}`
            : id === "port_pressure" ? (fc.features.length ? `Ports against normal: ${dayText(asOf?.from, { year: "auto" })} to ${dayText(asOf?.as_of)}` : "Ports against normal: none stored yet (a refresh and rebuild fill it)")
            : style.timed ? `Fighting and unrest: ${fc.features.length.toLocaleString()}${fc.capped ? " biggest" : ""} in view${fc.note ? ` (${fc.note})` : ""}`
            : bigNow.has(id) && fc.capped ? `${legend}: the ${fc.features.length.toLocaleString()} biggest of ${(fc.total ?? 0).toLocaleString()} in view (a big layer, read for the area in view): zoom in to see them all`
            : fc.loaded === false && fc.note ? `${legend}: ${fc.note}` : "";
          setNotes((cur) => ({ ...cur, [id]: note }));
        }).catch((e) => {
          if (n !== asked || !live) return;
          speedLayerDone(id, false);
          startedAt = 0;
          retryLater();
          const next = isLive ? Math.min(style.every ?? 60, 10 * 2 ** Math.max(0, fails - 1)) : style.every ?? 60;
          const why = late ? `no answer from the server in ${WAIT_S} s; asking again in ${next} s (or click to try now)`
            : String(e?.message ?? e);
          setNotes((cur) => ({ ...cur, [id]: `${LAYER_STYLE[id].legend}: ${why}` }));
          if (isLive) setLiveState((cur) => ({ ...cur, [id]: { ...cur[id], loading: false, every: style.every ?? 60, error: late ? why : `could not ask the server (${why})` } }));
        }).finally(() => clearTimeout(giveUp));
      };
      const soon = () => { if (timer) clearTimeout(timer); timer = setTimeout(load, 450); };
      if (!style.once) m.on("moveend", soon);
      if (style.timed || DATED_BIG.has(id) || id === "live_ships" || id === "live_planes" || id === "routes_flown" || id === "routes_airports") window.addEventListener("wm-layer-window", soon);
      if (id === CITY3D) window.addEventListener("wm-city3d-least", soon);
      const byMonth = id === "sea_ice" || id === "borders_then"; // follow the map's month (lib/mapMonth)
      if (byMonth) window.addEventListener("wm-map-month", soon);
      // Live layers ask again every so often, but not while the page is in a hidden tab (OpenSky
      // allows anonymous users only a few hundred requests a day).
      const busy = () => startedAt > 0 && Date.now() - startedAt < WAIT_S * 1000; // an ask still waiting for its answer
      const every = style.fetch === "live" ? setInterval(() => { if (!document.hidden && !busy()) load(); }, (style.every ?? 60) * 1000)
        : style.every ? setInterval(() => { if (!document.hidden) load(); }, style.every * 1000) : null; // night moves, clocks change
      // Back to a tab that was hidden (the timed asks wait meanwhile): ask at once if what shows is old.
      const onShow = () => { if (isLive && !document.hidden && !busy() && Date.now() - lastOk > (style.every ?? 60) * 1000) load(); };
      document.addEventListener("visibilitychange", onShow);
      if (isLive) askNow.current[id] = () => { fails = 0; load(); };
      load();
      dynamic.current[id] = () => {
        m.off("moveend", soon);
        window.removeEventListener("wm-layer-window", soon);
        window.removeEventListener("wm-city3d-least", soon);
        if (byMonth) window.removeEventListener("wm-map-month", soon);
        document.removeEventListener("visibilitychange", onShow);
        delete askNow.current[id];
        ctl?.abort();
        if (again) clearTimeout(again);
        if (timer) clearTimeout(timer);
        if (every) clearInterval(every);
        setNotes((cur) => { const { [id]: _gone, ...rest } = cur; return rest; });
        setLiveState((cur) => { const { [id]: _gone, ...rest } = cur; return rest; });
      };
    };
    const apply = () => {
      const want = new Set(layersKey ? layersKey.split(",") : []);
      for (const id of Object.keys(LAYER_STYLE)) {
        const lid = `ov-${id}`;
        if (!want.has(id)) {
          speedLayerDropped(id);
          dynamic.current[id]?.();
          delete dynamic.current[id];
          delete ovData.current[id];
          dropSpikes(m, id);
          if (m.getLayer(`${lid}-badge`)) m.removeLayer(`${lid}-badge`);
          if (m.getLayer(`${lid}-icon`)) m.removeLayer(`${lid}-icon`);
          if (m.getLayer(`${lid}-shape`)) m.removeLayer(`${lid}-shape`);
          dropHexes(m, id); hexNote(id, null);
          if (m.getLayer(lid)) m.removeLayer(lid);
          if (m.getSource(lid)) m.removeSource(lid);
          continue;
        }
        if (m.getLayer(lid)) continue;
        speedLayerStart(id);
        if (LAYER_STYLE[id].fetch) {
          m.addSource(lid, { type: "geojson", data: { type: "FeatureCollection", features: [] } });
          addLayer(id, lid);
          follow(id, lid);
          continue;
        }
        bigLayers().then((bigs) => {
          // Ticked again (or another layer ticked) before the big-layer list came: a newer run of this effect
          // handles it. This used to fall through to reading the whole layer: 41 MB of hospitals.
          if (!live || m.getLayer(lid) || !m.getStyle()) return "skip" as const;
          if (!bigs.has(id)) return "whole" as const;
          m.addSource(lid, { type: "geojson", data: { type: "FeatureCollection", features: [] } });
          addLayer(id, lid);
          follow(id, lid); // read for the area in view, biggest first (lib/layers bigLayers)
          return "window" as const;
        }).then((how) => how === "whole" ? layerData(id) : null).then((data) => {
          if (!data || !live || m.getLayer(lid) || !m.getStyle()) return;
          if (!m.getSource(lid)) m.addSource(lid, { type: "geojson", data: PLACE_LOOK[id] ? withLatScale(data) : data });
          addLayer(id, lid);
          ovData.current[id] = data;
          spikeSync.current(id);
          hexSync.current(id);
          speedLayerData(id, data.features?.length ?? 0);
          m.once("idle", () => speedLayerDone(id));
        }).catch(() => speedLayerDone(id, false));
      }
    };
    if (m.getLayer("hover")) apply();
    else onLoad.current.push(apply);
    return () => { live = false; };
  }, [layersKey]);
  useEffect(() => () => { Object.values(dynamic.current).forEach((stop) => stop()); }, []);

  // Spikes: layers drawn as upright spikes (lib/spikes) from the same points as their dots, which stay
  // see-through underneath for hover and click; and the country figure as one spike per country.
  const spikeLook: SpikeLook = { map_spike_height: settings.map_spike_height ?? 120, map_spike_width: settings.map_spike_width ?? 7,
    map_spike_join: settings.map_spike_join ?? "1", map_spike_scale: settings.map_spike_scale ?? "linear", map_spike_label: settings.map_spike_label !== false };
  const spikeLookRef = useRef(spikeLook);
  spikeLookRef.current = spikeLook;
  const spikesRef = useRef(spikes);
  spikesRef.current = spikes;
  spikeSync.current = (id: string) => {
    const m = map.current;
    if (!m || !m.getStyle()) return;
    const lid = `ov-${id}`;
    const want = !!spikesRef.current?.layers.includes(id) && !!SPIKES[id] && !!m.getLayer(lid);
    const data = ovData.current[id];
    if (!want || !data) { dropSpikes(m, id); return; }
    const look = spikeLookRef.current;
    const { fc, top } = spikeFeatures(id, shownBy(data, filters.current[id], m.getZoom()), look);
    watchSpikeImages(m);
    const sid = `sp-${id}`;
    const colour = spikeColour(LAYER_STYLE[id].paint() as Record<string, unknown>, SPIKES[id]);
    putSpikes(m, sid, fc, top, colour, look.map_spike_width);
    // The dots stay for hover and click, but unseen (and their symbols off).
    if (m.getLayer(lid) && m.getLayer(lid)?.type === "circle") {
      m.setPaintProperty(lid, "circle-opacity", 0);
      m.setPaintProperty(lid, "circle-stroke-opacity", 0);
    }
    if (m.getLayer(`${lid}-icon`)) m.setLayoutProperty(`${lid}-icon`, "visibility", "none");
  };
  // Hexagons (Settings > Map: Hexagons for crowded layers): a dot layer with more than HEX_FROM points in view
  // (or any, when set to always) is counted in hexagons instead, its dots kept unseen for hover and click.
  const [hexSizes, setHexSizes] = useState<Record<string, SizeOf>>({});
  useEffect(() => { layerSizes().then(setHexSizes).catch(() => undefined); }, []);
  const hexBy = useMemo(() => ({ ...(settings.map_hex_layers ?? {}), ...Object.fromEntries(hexOn.map((id) => [id, "on" as const])) }),
    [settings.map_hex_layers, hexOn.join(",")]); // eslint-disable-line react-hooks/exhaustive-deps
  const hexKey = JSON.stringify([settings.map_hexagons ?? "auto", hexBy, settings.map_hex_from ?? HEX_FROM, settings.map_hex_px ?? 26,
    settings.map_hex_number ?? {}, Object.keys(hexSizes).length, historyYear ?? null, undated]);
  const hexNow = () => ({ all: settings.map_hexagons ?? "auto", by: hexBy as Record<string, "auto" | "on" | "off">, from: settings.map_hex_from ?? HEX_FROM,
    px: settings.map_hex_px ?? 26, num: settings.map_hex_number ?? {}, sizes: hexSizes });
  const hexRef = useRef(hexNow());
  hexRef.current = hexNow();
  const hexNote = (id: string, text: string | null) => setNotes((cur) => {
    const k = `hex:${id}`;
    if ((cur[k] ?? null) === text) return cur;
    if (text === null) { const { [k]: _gone, ...rest } = cur; return rest; }
    return { ...cur, [k]: text };
  });
  hexSync.current = (id: string) => {
    const m = map.current;
    if (!m || !m.getStyle()) return;
    const lid = `ov-${id}`;
    const data = ovData.current[id];
    const layer = m.getLayer(lid);
    const { all, by, from, px, num, sizes } = hexRef.current;
    const own = by[id];
    const mode = own ?? (NO_HEX.has(id) ? "off" : all); // a layer's own choice wins; people dots stay dots unless asked
    if (!data || !layer || layer.type !== "circle" || mode === "off" || m.getLayer(`sp-${id}`)) { dropHexes(m, id); hexNote(id, null); return; }
    const b = m.getBounds();
    // The number in each hexagon: how many dots, or (the default where the layer has one) its figure added up,
    // the biggest or the average as the layer's Details page adds it up: people in major cities, MW of plants...
    const size = sizes[id];
    const byFigure = hexNumber(id, size, num) === "size" && size;
    // Count only the dots the map draws: for castles and historic places, those standing in the year shown
    // (the layer's filter), not every place the server sent for the area.
    const feats = id === "historic_places"
      ? data.features.filter((f) => historicShown(f.properties as Record<string, unknown>, yearState.current ?? null, undatedState.current))
      : data.features;
    const { hexes, max, inView, withValue } = hexbin(feats, m.getZoom(), [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()], px,
      byFigure ? { prop: size.prop, how: size.total, decimals: size.decimals } : undefined);
    const many = Math.max(inView, Number((data as { total?: number }).total ?? 0)); // a big layer sends only the biggest in view
    if (mode === "auto" && many <= from) { dropHexes(m, id); hexNote(id, null); return; }
    const { unit } = scaleHexes(hexes, { fromMin: !!byFigure && size.total !== "sum", decimals: byFigure ? size.decimals : 0 });
    putHexes(m, id, hexes);
    const label = MAP_LAYERS.find((l) => l.id === id)?.label ?? id;
    const part = (data as { capped?: boolean }).capped ? ` (the ${inView.toLocaleString()} biggest of ${many.toLocaleString()})` : "";
    const unitWords = [unit, byFigure ? size.unit : ""].filter(Boolean).join(" of ");
    const what = byFigure
      ? `${size.total === "sum" ? "each hexagon shows the total" : size.total === "max" ? "each hexagon shows the biggest" : "each hexagon shows the average"} ${size.label.toLowerCase()}${unitWords ? `, in ${unitWords}` : ""}`
        + (withValue < inView ? `, from the ${withValue.toLocaleString()} with a figure` : "")
      : `each hexagon shows how many${unit ? `, in ${unit}` : ""}`;
    hexNote(id, `${label}: ${many.toLocaleString()} in view${part}, in ${hexes.length.toLocaleString()} hexagons; ${what} (darker red = more)${mode === "auto"
      ? `, as there are over ${from.toLocaleString()}: zoom in for dots` : ""}. Change it in Layers${id === "historic_places" && typeof yearState.current === "number" ? " > History mode" : ""}`);
  };
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    const run = () => { for (const id of Object.keys(ovData.current)) hexSync.current(id); };
    run();
    m.on("moveend", run);
    return () => { m.off("moveend", run); };
  }, [hexKey]);
  const spikesKey = spikes ? `${spikes.layers.join(",")}|${spikes.country}` : "";
  const spikeLookKey = JSON.stringify(spikeLook);
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    const apply = () => { for (const id of Object.keys(SPIKES)) spikeSync.current(id); };
    if (m.getLayer("hover")) apply();
    else onLoad.current.push(apply);
  }, [spikesKey, spikeLookKey, layersKey, settings.map_place_icons, settings.map_real_size]); // eslint-disable-line react-hooks/exhaustive-deps

  // The country figure as spikes, at each country's middle, coloured as the map colours it, over faded countries.
  const countrySpikes = !!spikes?.country && values.length > 0;
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    let live = true;
    const apply = () => {
      if (!countrySpikes) {
        removeSpikes(m, "sp-country");
        if (m.getLayer("sp-country-veil")) m.removeLayer("sp-country-veil");
        return;
      }
      countryCentres().then((centres) => {
        if (!live || !m.getStyle()) return;
        const pts: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: values.flatMap((v) => {
          const c = centres[v.entity_id];
          const name = geo.current?.features.find((f) => f.properties?.iso3 === v.entity_id)?.properties?.name ?? v.entity_id;
          return c && Number.isFinite(v.value) ? [{ type: "Feature" as const, geometry: { type: "Point" as const, coordinates: c },
            properties: { value: v.value, name, iso3: v.entity_id } }] : [];
        }) };
        const look = spikeLookRef.current;
        const def = { value: (p: Record<string, unknown>) => (typeof p.value === "number" ? p.value : null), what: unit,
          label: (_v: number, p: Record<string, unknown>) => { const t = formatValue(p.value as number, unit, decimals); return `${p.name}: ${/[a-z%$]/i.test(t) || !unit ? t : `${t} ${unit}`}`; } };
        const { fc, top } = spikeFeatures(COUNTRY_SPIKE, pts, look, def);
        watchSpikeImages(m);
        if (!m.getLayer("sp-country-veil") && m.getLayer("fill")) {
          const order = m.getStyle().layers.map((l) => l.id);
          m.addLayer({ id: "sp-country-veil", type: "fill", source: "countries",
            paint: { "fill-color": cssVar("--surface") || "#fff", "fill-opacity": 0.55 } }, order[order.indexOf("fill") + 1]);
        }
        putSpikes(m, "sp-country", fc, top, ["to-string", colorExpression(scale, styleLand(styleRef.current, noDataColour(globeLook)), [])] as unknown as ExpressionSpecification, look.map_spike_width);
      }).catch(() => {});
    };
    if (m.getLayer("hover")) apply();
    else onLoad.current.push(apply);
    return () => { live = false; };
  }, [countrySpikes, byIso, scale, spikeLookKey, globeKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // A clicked ship's or plane's journey: drawn above the overlays, removed when its card closes.
  drawJourney.current = (fc) => {
    const m = map.current;
    if (!m || !m.getStyle()) return;
    if (!fc) {
      for (const id of ["journey-ahead", "journey-guess", "journey-path", "journey-ends"]) if (m.getLayer(id)) m.removeLayer(id);
      if (m.getSource("journey")) m.removeSource("journey");
      return;
    }
    const src = m.getSource("journey") as GeoJSONSource | undefined;
    if (src) { src.setData(fc); return; }
    m.addSource("journey", { type: "geojson", data: fc });
    const before = m.getLayer("hover") ? "hover" : undefined;
    m.addLayer({ id: "journey-path", type: "line", source: "journey", filter: ["==", ["get", "part"], "path"],
      paint: { "line-color": ["case", ["has", "height_m"], heightColour, "#f08c00"] as unknown as maplibregl.ExpressionSpecification, "line-width": 2.5, "line-opacity": 0.9 },
      layout: { "line-cap": "round", "line-join": "round" } }, before);
    m.addLayer({ id: "journey-ahead", type: "line", source: "journey", filter: ["==", ["get", "part"], "ahead"],
      paint: { "line-color": "#f08c00", "line-width": 2, "line-dasharray": [2, 2], "line-opacity": 0.8 } }, before);
    m.addLayer({ id: "journey-guess", type: "line", source: "journey", filter: ["==", ["get", "part"], "guess"],
      paint: { "line-color": "#f08c00", "line-width": 2, "line-dasharray": [0.6, 2.2], "line-opacity": 0.65 }, layout: { "line-cap": "round" } }, before);
    m.addLayer({ id: "journey-ends", type: "circle", source: "journey", filter: ["==", ["get", "part"], "end"],
      paint: { "circle-radius": 5, "circle-color": cssVar("--surface"), "circle-stroke-color": "#f08c00", "circle-stroke-width": 2.5 } }, before);
  };
  const journeyCard = info?.layer === "live_ships" || info?.layer === "live_planes" || info?.layer === "live_trains" ? info.title : "";
  useEffect(() => { if (!journeyCard) drawJourney.current(null); }, [journeyCard]);

  // Disputed figures: thin diagonal stripes over the country's colour, so the colour still reads.
  const hatchKey = hatched.join(",");
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    const apply = () => {
      const ids = hatchKey ? hatchKey.split(",") : [];
      if (!m.hasImage("sure-hatch")) {
        const n = 8;
        const c = document.createElement("canvas");
        c.width = n; c.height = n;
        const g = c.getContext("2d");
        if (!g) return;
        g.strokeStyle = cssVar("--ink");
        g.globalAlpha = 0.45;
        g.lineWidth = 1;
        g.beginPath();
        g.moveTo(0, n); g.lineTo(n, 0);
        g.moveTo(-1, 1); g.lineTo(1, -1);
        g.moveTo(n - 1, n + 1); g.lineTo(n + 1, n - 1);
        g.stroke();
        m.addImage("sure-hatch", g.getImageData(0, 0, n, n), { pixelRatio: 1 });
      }
      const filter: maplibregl.FilterSpecification = ["in", ["get", "iso3"], ["literal", ids]];
      if (!m.getLayer("sure-hatch")) {
        m.addLayer({ id: "sure-hatch", type: "fill", source: "countries", filter,
          paint: { "fill-pattern": "sure-hatch", "fill-opacity": 0.8 } }, m.getLayer("line") ? "line" : undefined);
      } else m.setFilter("sure-hatch", filter);
    };
    if (m.getSource("countries")) apply();
    else onLoad.current.push(apply);
  }, [hatchKey]);

  // The countries that rely on the clicked feature, outlined.
  const dependsKey = info?.countries?.map((c) => c.id).join(",") ?? "";
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    const apply = () => {
      const ids = dependsKey ? dependsKey.split(",") : [];
      const filter: maplibregl.FilterSpecification = ["in", ["get", "iso3"], ["literal", ids]];
      if (!m.getLayer("ov-depends")) {
        m.addLayer({ id: "ov-depends", type: "line", source: "countries", filter, layout: { "line-join": "round" },
          paint: { "line-color": cssVar("--series-2"), "line-width": 2.6 } });
      } else m.setFilter("ov-depends", filter);
      if (reachOn.current) syncCoastLines(m);
    };
    if (m.getSource("countries")) apply();
    else onLoad.current.push(apply);
  }, [dependsKey]);

  // Places to mark: a dot each, sized by its size (square root, so area follows it).
  const pointsKey = points ? points.map((p) => `${p.id}:${p.size}:${p.color ?? ""}`).join(",") : null;
  useEffect(() => {
    const m = map.current;
    if (!m || pointsKey === null) return;
    const apply = () => {
      const pts = points ?? [];
      const top = pointsTop ?? Math.max(1, ...pts.map((p) => p.size));
      const data: GeoJSON.FeatureCollection = {
        type: "FeatureCollection",
        features: [...pts].sort((a, b) => b.size - a.size).map((p) => ({
          type: "Feature", geometry: { type: "Point", coordinates: [p.lng, p.lat] },
          properties: { city: p.id, name: p.name, text: p.text ?? "", r: 2.5 + 11 * Math.sqrt(Math.max(0, p.size) / top),
            capital: p.capital ? 1 : 0, color: p.color ?? cssVar("--series-1") },
        })),
      };
      const src = m.getSource("ov-points") as GeoJSONSource | undefined;
      if (src) src.setData(data);
      else {
        m.addSource("ov-points", { type: "geojson", data });
        m.addLayer({ id: "ov-points", type: "circle", source: "ov-points", paint: {
          "circle-color": ["get", "color"], "circle-opacity": 0.75, "circle-radius": ["get", "r"],
          "circle-stroke-color": ["case", ["==", ["get", "capital"], 1], cssVar("--ink"), cssVar("--surface")],
          "circle-stroke-width": ["case", ["==", ["get", "capital"], 1], 1.6, 0.8],
        } });
      }
      if (fitPoints && pts.length) {
        // Kept inside what the map can show: a point at the South Pole (Antarctic stations)
        // plus the padding would be below -90 and stop the page.
        const ok = pts.filter((p) => Number.isFinite(p.lng) && Number.isFinite(p.lat));
        const lngs = ok.map((p) => p.lng), lats = ok.map((p) => p.lat);
        const pad = ok.length === 1 ? 2 : 0.5;
        const lat = (v: number) => Math.max(-85, Math.min(85, v)), lng = (v: number) => Math.max(-180, Math.min(180, v));
        if (ok.length) m.fitBounds([[lng(Math.min(...lngs) - pad), lat(Math.min(...lats) - pad)], [lng(Math.max(...lngs) + pad), lat(Math.max(...lats) + pad)]],
          { padding: 30, maxZoom: 6, duration: 0 });
      }
    };
    if (m.getLayer("hover")) apply();
    else onLoad.current.push(apply);
  }, [pointsKey, fitPoints, pointsTop]);

  // Routes between countries: curved lines from each exporter to its buyer, wider for more.
  const linesKey = lines ? lines.map((l) => `${l.from}>${l.to}:${l.value}:${l.color ?? ""}:${l.dash ? 1 : 0}:${l.fromAt ?? ""}:${l.toAt ?? ""}:${l.width ?? ""}`).join(",") : null;
  useEffect(() => {
    const m = map.current;
    if (!m || linesKey === null) return;
    let live = true;
    const apply = () => countryCentres().then((c) => {
      if (!live || !map.current) return;
      const end = (iso: string, at?: [number, number]) => at ?? c[iso];
      const ls = (lines ?? []).filter((l) => end(l.from, l.fromAt) && end(l.to, l.toAt));
      const top = Math.max(1, ...ls.map((l) => l.value));
      const data: GeoJSON.FeatureCollection = {
        type: "FeatureCollection",
        features: [...ls].sort((a, b) => a.value - b.value).map((l) => ({
          type: "Feature", geometry: { type: "LineString", coordinates: arc(end(l.from, l.fromAt), end(l.to, l.toAt)) },
          properties: { w: l.width ?? 0.8 + 7 * Math.sqrt(l.value / top), label: l.text ?? "", dash: !!l.dash, ...(l.color ? { color: l.color } : {}) },
        })),
      };
      const src = m.getSource("ov-lines") as GeoJSONSource | undefined;
      if (src) src.setData(data);
      else {
        const accent = cssVar("--accent") || cssVar("--series-1");
        const color = ["coalesce", ["get", "color"], accent] as unknown as ExpressionSpecification;
        m.addSource("ov-lines", { type: "geojson", data });
        m.addLayer({ id: "ov-lines", type: "line", source: "ov-lines", filter: ["!", ["get", "dash"]], layout: { "line-cap": "round" }, paint: {
          "line-color": color, "line-opacity": 0.6, "line-width": ["get", "w"],
        } }, m.getLayer("hover") ? "hover" : undefined);
        m.addLayer({ id: "ov-lines-dash", type: "line", source: "ov-lines", filter: ["get", "dash"], paint: {
          "line-color": color, "line-opacity": 0.6, "line-width": ["get", "w"], "line-dasharray": [2, 1.5],
        } }, m.getLayer("hover") ? "hover" : undefined);
      }
    });
    if (m.getLayer("hover")) apply();
    else onLoad.current.push(apply);
    return () => { live = false; };
  }, [linesKey]);

  // Countries outlined in a colour: a line layer over the country shapes, coloured per country.
  const outlinesKey = outlines ? outlines.map((o) => `${o.entity}:${o.color}`).join(",") : null;
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    const apply = () => {
      const list = outlines ?? [];
      if (!list.length) {
        if (m.getLayer("ov-outline")) m.removeLayer("ov-outline");
        if (reachOn.current) syncCoastLines(m);
        return;
      }
      const color = ["match", ["get", "iso3"], ...list.flatMap((o) => [o.entity, o.color]), "rgba(0,0,0,0)"] as unknown as ExpressionSpecification;
      const filter = ["in", ["get", "iso3"], ["literal", list.map((o) => o.entity)]] as maplibregl.FilterSpecification;
      if (!m.getLayer("ov-outline")) {
        m.addLayer({ id: "ov-outline", type: "line", source: "countries", filter, layout: { "line-join": "round" },
          paint: { "line-color": color, "line-width": ["interpolate", ["linear"], ["zoom"], 0, 1.6, 5, 3] } }, "hover");
      } else {
        m.setFilter("ov-outline", filter);
        m.setPaintProperty("ov-outline", "line-color", color);
      }
      if (reachOn.current) syncCoastLines(m);
    };
    if (m.getLayer("hover")) apply();
    else onLoad.current.push(apply);
  }, [outlinesKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // Markers: solid dots, or rings for things only reported so far; older ones fainter.
  const marksKey = marks ? marks.map((k) => `${k.key}:${k.color}:${k.hollow ? 1 : 0}:${k.opacity ?? 1}:${k.r ?? 5}:${k.text ?? ""}`).join(",") : null;
  useEffect(() => {
    const m = map.current;
    if (!m || marksKey === null) return;
    const apply = () => {
      const data: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: (marks ?? []).map((k) => ({
        type: "Feature", geometry: { type: "Point", coordinates: [k.lng, k.lat] },
        properties: { key: k.key, color: k.color, hollow: k.hollow ? 1 : 0, r: k.r ?? 5, o: k.opacity ?? 1, label: k.label, href: k.href ?? "",
          text: k.text ?? "" } })) };
      const src = m.getSource("ov-marks") as GeoJSONSource | undefined;
      if (src && m.getLayer("ov-marks")) { src.setData(data); return; }
      if (src) { if (m.getLayer("ov-marks-text")) m.removeLayer("ov-marks-text"); m.removeSource("ov-marks"); } // layers lost: draw again
      m.addSource("ov-marks", { type: "geojson", data });
      m.addLayer({ id: "ov-marks", type: "circle", source: "ov-marks", paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 0, ["*", ["get", "r"], 0.8], 5, ["*", ["get", "r"], 1.5]],
        "circle-color": ["get", "color"], "circle-opacity": ["case", ["==", ["get", "hollow"], 1], 0, ["*", 0.85, ["get", "o"]]],
        "circle-stroke-color": ["case", ["==", ["get", "hollow"], 1], ["get", "color"], cssVar("--surface")],
        "circle-stroke-width": ["case", ["==", ["get", "hollow"], 1], 2, 1], "circle-stroke-opacity": ["get", "o"],
      } }, "hover");
      // Names beside the marks that carry one (the best-known events on the World-in-year maps).
      m.addLayer({ id: "ov-marks-text", type: "symbol", source: "ov-marks", filter: ["!=", ["get", "text"], ""],
        layout: { "text-field": ["get", "text"], "text-font": LABEL_FONT, "text-size": 11, "text-anchor": "left", "text-offset": [0.9, 0], "text-optional": true,
          "text-max-width": 12 },
        paint: { "text-color": cssVar("--ink"), "text-halo-color": cssVar("--surface"), "text-halo-width": 1.5, "text-opacity": ["get", "o"] } }, "hover");
    };
    if (m.getLayer("hover")) apply();
    else onLoad.current.push(apply);
  }, [marksKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // News (see MapNews): town dots in a clustered source, drawn as circles while alone; touching dots and the
  // country badges are HTML rings (a ring of slot colours round the number), kept above every map layer.
  const newsKey = news ? JSON.stringify([news.colors, news.dots.map((d) => [d.key, d.slot, d.r, d.opacity, d.hollow ? 1 : 0]),
    news.badges.map((b) => [b.key, b.slots, b.opacity])]) : "";
  const newsRef = useRef(news);
  newsRef.current = news;
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    const markers = new Map<string, maplibregl.Marker>(); // "c:<cluster id>" or "b:<badge key>"
    const tip = new maplibregl.Popup({ closeButton: false, closeOnClick: false, maxWidth: "320px", className: "map-popup" });
    let live = true;
    const ring = (slots: number[], colors: string[], n: number, badge: boolean, opacity: number, label: string, onClick: () => void) => {
      const r = Math.round((badge ? 10 : 9) + Math.sqrt(n) * (badge ? 2.4 : 2));
      const w = Math.max(3, Math.round(r * 0.32)), size = 2 * r + (badge ? 6 : 2), c = size / 2, rr = r - w / 2;
      let a = 0, arcs = "";
      const total = slots.reduce((x, y) => x + y, 0) || 1;
      slots.forEach((k, i) => {
        if (!k) return;
        const b = a + (k / total) * Math.PI * 2;
        const col = colors[i] ?? "#888";
        if (k === total) arcs += `<circle cx="${c}" cy="${c}" r="${rr}" fill="none" stroke="${col}" stroke-width="${w}"/>`;
        else {
          const p = (t: number) => `${(c + rr * Math.sin(t)).toFixed(2)} ${(c - rr * Math.cos(t)).toFixed(2)}`;
          arcs += `<path d="M${p(a)}A${rr} ${rr} 0 ${b - a > Math.PI ? 1 : 0} 1 ${p(b - 0.0001)}" fill="none" stroke="${col}" stroke-width="${w}"/>`;
        }
        a = b;
      });
      const el = document.createElement("div");
      el.className = "news-ring";
      el.style.cssText = `width:${size}px;height:${size}px;opacity:${opacity};cursor:pointer`;
      el.innerHTML = `<svg width="${size}" height="${size}" aria-hidden="true">`
        + (badge ? `<circle cx="${c}" cy="${c}" r="${r + 2}" fill="none" stroke="#1d2421" stroke-width="1" stroke-dasharray="2 2"/>` : "")
        + `<circle cx="${c}" cy="${c}" r="${r}" fill="#fff" stroke="rgba(0,0,0,.25)" stroke-width=".6"/>${arcs}`
        + `<text x="${c}" y="${c + 4}" text-anchor="middle" font-size="${Math.max(11, Math.min(15, r * 0.75))}" font-weight="600" fill="#1d2421">${n}</text></svg>`;
      el.setAttribute("role", "button");
      el.setAttribute("aria-label", label.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim());
      el.addEventListener("click", (e) => { e.stopPropagation(); tip.remove(); onClick(); });
      el.addEventListener("mouseenter", () => { tip.setHTML(label); const mk = [...markers.values()].find((x) => x.getElement() === el); if (mk) tip.setLngLat(mk.getLngLat()).addTo(m); });
      el.addEventListener("mouseleave", () => tip.remove());
      return el;
    };
    const syncClusters = () => {
      const nw = newsRef.current;
      if (!live || !nw || !m.getSource("ov-news") || !m.isSourceLoaded("ov-news")) return;
      const src = m.getSource("ov-news") as GeoJSONSource;
      const seen = new Set<string>();
      for (const f of m.querySourceFeatures("ov-news")) {
        const p = f.properties as Record<string, number>;
        if (!p?.cluster) continue;
        const id = `c:${p.cluster_id}`;
        if (seen.has(id)) continue;
        seen.add(id);
        if (markers.has(id)) continue;
        const slots = nw.colors.map((_, i) => p[`s${i}`] ?? 0);
        const n = p.point_count;
        const at = (f.geometry as GeoJSON.Point).coordinates as [number, number];
        const label = `<b>${n} news stories close together</b><br/>${slots.map((k, i) => [k, i]).filter(([k]) => k).sort((x, y) => y[0] - x[0]).slice(0, 4)
          .map(([k, i]) => `<i style="display:inline-block;width:8px;height:8px;border-radius:4px;background:${nw.colors[i]}"></i> ${k}`).join(" &nbsp;")}`
          + "<br/><span class=\"muted\">Click to list them; zoom in to split them</span>";
        const el = ring(slots, nw.colors, n, false, p.o ?? 1, label, () => {
          src.getClusterLeaves(p.cluster_id, 1000, 0).then((leaves) =>
            newsPick.current?.(leaves.map((l) => String(l.properties?.key ?? "")).filter(Boolean), `${n} stories close together`)).catch(() => undefined);
        });
        markers.set(id, new maplibregl.Marker({ element: el }).setLngLat(at).addTo(m));
      }
      for (const [id, mk] of markers) if (id.startsWith("c:") && !seen.has(id)) { mk.remove(); markers.delete(id); }
    };
    const apply = () => {
      if (!live) return;
      const nw = newsRef.current;
      const data: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: (nw?.dots ?? []).map((d) => ({
        type: "Feature", geometry: { type: "Point", coordinates: [d.lng, d.lat] },
        properties: { key: d.key, slot: d.slot, color: nw!.colors[d.slot] ?? "#888", r: d.r, o: d.opacity, hollow: d.hollow ? 1 : 0, label: d.label } })) };
      const n = nw?.colors.length ?? 0;
      if (m.getLayer("ov-news")) m.removeLayer("ov-news");
      if (m.getSource("ov-news")) m.removeSource("ov-news");
      if (nw) {
        const sums: Record<string, ExpressionSpecification> = {};
        for (let i = 0; i < n; i++) sums[`s${i}`] = ["+", ["case", ["==", ["get", "slot"], i], 1, 0]] as unknown as ExpressionSpecification;
        sums.o = ["max", ["get", "o"]] as unknown as ExpressionSpecification;
        m.addSource("ov-news", { type: "geojson", data, cluster: true, clusterRadius: 22, clusterMaxZoom: 13,
          clusterProperties: sums as unknown as Record<string, ExpressionSpecification> });
        m.addLayer({ id: "ov-news", type: "circle", source: "ov-news", filter: ["!", ["has", "point_count"]], paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 0, ["*", ["get", "r"], 0.8], 5, ["*", ["get", "r"], 1.3]],
          "circle-color": ["get", "color"], "circle-opacity": ["case", ["==", ["get", "hollow"], 1], 0, ["*", 0.9, ["get", "o"]]],
          "circle-stroke-color": ["case", ["==", ["get", "hollow"], 1], ["get", "color"], "#ffffff"],
          "circle-stroke-width": ["case", ["==", ["get", "hollow"], 1], 2, 1], "circle-stroke-opacity": ["get", "o"],
        } }); // on top of every other layer, hexagons included
      }
      for (const mk of markers.values()) mk.remove();
      markers.clear();
      for (const b of nw?.badges ?? []) {
        const total = b.slots.reduce((x, y) => x + y, 0);
        const el = ring(b.slots, nw!.colors, total, true, b.opacity, b.label, () => newsPick.current?.(b.keys, b.title));
        markers.set(`b:${b.key}`, new maplibregl.Marker({ element: el }).setLngLat([b.lng, b.lat]).addTo(m));
      }
      syncClusters();
    };
    if (m.getLayer("hover")) apply();
    else onLoad.current.push(apply);
    m.on("render", syncClusters);
    return () => {
      live = false;
      m.off("render", syncClusters);
      tip.remove();
      for (const mk of markers.values()) mk.remove();
    };
  }, [newsKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // Shapes of past states over the countries, under the outlines and dots.
  const areasKey = areas?.key ?? null;
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    const apply = () => {
      const data = areas?.data ?? { type: "FeatureCollection" as const, features: [] };
      const src = m.getSource("ov-areas") as GeoJSONSource | undefined;
      if (src) { src.setData(data); return; }
      if (!areas) return;
      m.addSource("ov-areas", { type: "geojson", data });
      m.addLayer({ id: "ov-areas", type: "fill", source: "ov-areas", layout: { "fill-sort-key": ["coalesce", ["get", "sort"], 0] },
        paint: { "fill-color": ["get", "color"], "fill-opacity": ["coalesce", ["get", "opacity"], 0.6] } }, "line");
      // Areas marked hatch (an alliance member suspended): stripes over their colour.
      if (!m.hasImage("area-hatch")) {
        const n = 10;
        const c = document.createElement("canvas");
        c.width = n; c.height = n;
        const g = c.getContext("2d");
        if (g) {
          g.strokeStyle = "#ffffff";
          g.globalAlpha = 0.75;
          g.lineWidth = 2;
          g.beginPath();
          g.moveTo(0, n); g.lineTo(n, 0);
          g.moveTo(-2, 2); g.lineTo(2, -2);
          g.moveTo(n - 2, n + 2); g.lineTo(n + 2, n - 2);
          g.stroke();
          m.addImage("area-hatch", g.getImageData(0, 0, n, n), { pixelRatio: 1 });
        }
      }
      if (m.hasImage("area-hatch")) m.addLayer({ id: "ov-areas-hatch", type: "fill", source: "ov-areas", filter: ["==", ["get", "hatch"], true],
        paint: { "fill-pattern": "area-hatch", "fill-opacity": 0.7 } }, "line");
      // Each area's own outline colour and width when it has one (alliances: the second bloc outlined), else a thin dark line.
      m.addLayer({ id: "ov-areas-line", type: "line", source: "ov-areas",
        paint: { "line-color": ["coalesce", ["get", "line"], cssVar("--ink")], "line-width": ["coalesce", ["get", "lw"], 0.6],
          "line-opacity": ["coalesce", ["get", "lo"], 0.55] } }, "hover");
    };
    if (m.getLayer("hover")) apply();
    else onLoad.current.push(apply);
  }, [areasKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // The cartogram: circles just over the country borders (under the dots and lines of other layers),
  // a veil over the country colours when they are faded or plain, and labels sized for the zoom.
  const cartoShapes = cartogram?.shapes ?? null;
  const cartoUnder = cartogram?.under ?? null;
  const cartoFills = cartogram?.fills ?? null;
  const cartoRef = useRef(cartogram);
  cartoRef.current = cartogram;
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    const ids = ["ov-carto-label", "ov-carto-line", "ov-carto-fill", "ov-carto", "ov-carto-veil"];
    const apply = () => {
      const c = cartoRef.current;
      if (!c) {
        for (const id of ids) if (m.getLayer(id)) m.removeLayer(id);
        for (const id of ["ov-carto", "ov-carto-label", "ov-carto-fill"]) if (m.getSource(id)) m.removeSource(id);
        return;
      }
      const veil = c.under === "c" ? 0 : c.under === "f" ? 0.62 : 0.88;
      const order = m.getStyle().layers.map((l) => l.id);
      const after = (id: string) => order[order.indexOf(id) + 1];
      if (!m.getLayer("ov-carto-veil")) {
        m.addLayer({ id: "ov-carto-veil", type: "fill", source: "countries",
          paint: { "fill-color": cssVar("--surface") || "#fff", "fill-opacity": veil } }, after("fill"));
      } else m.setPaintProperty("ov-carto-veil", "fill-opacity", veil);
      const src = m.getSource("ov-carto") as GeoJSONSource | undefined;
      const fills = c.fills ?? { type: "FeatureCollection" as const, features: [] };
      // With a fill figure the empty part is paler, so the level reads clearly.
      const shell = c.fills ? 0.25 : 0.5;
      if (src) {
        src.setData(c.shapes);
        (m.getSource("ov-carto-label") as GeoJSONSource | undefined)?.setData(c.labels);
        (m.getSource("ov-carto-fill") as GeoJSONSource | undefined)?.setData(fills);
        m.setPaintProperty("ov-carto", "fill-opacity", shell);
      } else {
        m.addSource("ov-carto", { type: "geojson", data: c.shapes });
        m.addSource("ov-carto-label", { type: "geojson", data: c.labels });
        m.addSource("ov-carto-fill", { type: "geojson", data: fills });
        const before = after("line");
        m.addLayer({ id: "ov-carto", type: "fill", source: "ov-carto",
          paint: { "fill-color": ["get", "color"], "fill-opacity": shell } }, before);
        m.addLayer({ id: "ov-carto-fill", type: "fill", source: "ov-carto-fill",
          paint: { "fill-color": ["get", "color"], "fill-opacity": 0.85 } }, before);
        m.addLayer({ id: "ov-carto-line", type: "line", source: "ov-carto",
          paint: { "line-color": ["get", "color"], "line-width": 1.1 } }, before);
        m.addLayer({ id: "ov-carto-label", type: "symbol", source: "ov-carto-label",
          layout: { "text-field": "", "text-font": LABEL_FONT, "text-size": 11, "text-allow-overlap": true, "text-ignore-placement": true,
            "text-line-height": 1.15, "text-max-width": 8 },
          paint: { "text-color": cssVar("--ink"), "text-halo-color": cssVar("--surface"), "text-halo-width": 1 } }, before);
      }
      sizeLabels();
    };
    // Names on circles big enough at this zoom, codes on middling ones, nothing on small ones.
    const sizeLabels = () => {
      if (!m.getLayer("ov-carto-label")) return;
      const f = (512 * 2 ** m.getZoom()) / 1000; // sheet px (lib/cartogram) to screen px
      m.setLayoutProperty("ov-carto-label", "text-field", ["case",
        [">=", ["get", "r"], 30 / f], ["concat", ["get", "name"], "\n", ["get", "short"]],
        [">=", ["get", "r"], 11 / f], ["get", "iso3"], ""]);
      m.setLayoutProperty("ov-carto-label", "text-size", ["min", 15, ["max", 8, ["*", ["get", "r"], f / 3.4]]]);
    };
    if (m.getLayer("hover")) apply();
    else onLoad.current.push(apply);
    m.on("zoomend", sizeLabels);
    return () => { m.off("zoomend", sizeLabels); };
  }, [cartoShapes, cartoUnder, cartoFills]); // eslint-disable-line react-hooks/exhaustive-deps

  const pathsKey = paths ? paths.map((p) => `${p.key}:${p.stops.length}:${p.color}`).join(",") : null;
  useEffect(() => {
    const m = map.current;
    if (!m || pathsKey === null) return;
    const apply = () => {
      const list = paths ?? [];
      // Lines that cross the date line are drawn the short way round (MapLibre wraps longitudes past 180).
      const unwrap = (stops: { lng: number; lat: number }[]) => {
        const out: [number, number][] = [];
        for (const s of stops) {
          let x = s.lng;
          if (out.length) {
            const prev = out[out.length - 1][0];
            while (x - prev > 180) x -= 360;
            while (prev - x > 180) x += 360;
          }
          out.push([x, s.lat]);
        }
        return out;
      };
      const arcs = (stops: { lng: number; lat: number }[]) => unwrap(stops.slice(1).flatMap((b, i) =>
        greatCircle([stops[i].lng, stops[i].lat], [b.lng, b.lat], 48).slice(i ? 1 : 0).map(([lng, lat]) => ({ lng, lat }))));
      const lines: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: list.map((p) => ({
        type: "Feature", geometry: { type: "LineString", coordinates: p.curve ? arcs(p.stops) : unwrap(p.stops) }, properties: { color: p.color, label: p.label } })) };
      const stops: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: list.flatMap((p) => p.stops.map((s) => ({
        type: "Feature" as const, geometry: { type: "Point" as const, coordinates: [s.lng, s.lat] }, properties: { color: p.color, label: s.label } }))) };
      const a = m.getSource("ov-paths") as GeoJSONSource | undefined;
      if (a) { a.setData(lines); (m.getSource("ov-pathstops") as GeoJSONSource).setData(stops); return; }
      m.addSource("ov-paths", { type: "geojson", data: lines });
      m.addSource("ov-pathstops", { type: "geojson", data: stops });
      m.addLayer({ id: "ov-paths", type: "line", source: "ov-paths", layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": ["get", "color"], "line-width": 2, "line-dasharray": [2, 1.5] } }, "hover");
      m.addLayer({ id: "ov-pathstops", type: "circle", source: "ov-pathstops", paint: {
        "circle-radius": 3.5, "circle-color": ["get", "color"], "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 1 } });
    };
    if (m.getLayer("hover")) apply();
    else onLoad.current.push(apply);
  }, [pathsKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // Outline the country hovered in a linked panel.
  useEffect(() => {
    const m = map.current;
    if (!m || !hovered) return;
    const id = hovered;
    const apply = () => m.setFeatureState({ source: "countries", id }, { linked: true });
    const clear = () => { if (m.getSource("countries")) m.setFeatureState({ source: "countries", id }, { linked: false }); };
    if (m.getSource("countries")) apply();
    else onLoad.current.push(apply);
    return clear;
  }, [hovered]);

  // Follow and lead the other maps in the group, and keep where this one looked.
  const camKey = camera ? `${camera.id}|${camera.group}|${camera.linked !== false}` : "";
  useEffect(() => {
    const m = map.current;
    if (!m || !camera) return;
    const { bus, id, group } = camera;
    const linked = camera.linked !== false;
    const unsubscribe = linked ? bus.subscribe(id, group, (c) => m.jumpTo(c)) : () => undefined;
    const start = (linked ? bus.last.get(group) : undefined) ?? bus.own.get(id);
    if (start) m.jumpTo(start);
    const here = () => { const c = m.getCenter(); return { center: [c.lng, c.lat] as [number, number], zoom: m.getZoom() }; };
    const onMove = () => { if (linked) bus.publish(id, group, here()); };
    const view = () => {
      const b = m.getBounds();
      bus.setView(id, [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()].map((x) => x.toFixed(2)).join(","));
    };
    const onEnd = () => { bus.keep(id, here()); view(); };
    m.on("move", onMove);
    m.on("moveend", onEnd);
    if (m.loaded()) view(); else m.once("load", view);
    return () => {
      unsubscribe();
      m.off("move", onMove);
      m.off("moveend", onEnd);
    };
  }, [camKey]);

  const selectedKey = selected.join(",");
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    const apply = () => {
      if (!m.getLayer("selected")) return;
      m.setFilter("selected", ["in", ["get", "iso3"], ["literal", selectedKey ? selectedKey.split(",") : []]]);
      if (reachOn.current) syncCoastLines(m);
    };
    if (m.getLayer("selected")) apply();
    else onLoad.current.push(apply);
  }, [selectedKey]);

  useEffect(() => { const z = map.current?.doubleClickZoom; if (z) { if (doubleClick) z.disable(); else z.enable(); } }, [doubleClick]);

  return (
    <div className={[fill ? "map-fill" : "", mapStyle ? `map-style map-style-${mapStyle}` : ""].filter(Boolean).join(" ") || undefined}>
      <div className="map-wrap"><div ref={el} className="map" />
        <CityDive map={diveMap} />
        {watchAt && <WatchedPopup map={diveMap} lon={watchAt.lon} lat={watchAt.lat} onClose={() => setWatchAt(null)} />}
        {mapKey && hydrated && (
          <KeyCard k={mapKey} scale={hideScale ? null : scale} unit={unit} values={values} legend={legend}
            fuelsShown={layers.includes("power_plants") || layers.includes("power_sites")} fuels={fuels} setFuels={setFuels}
            metalsShown={layers.includes("big_mines")} metals={metals} setMetals={setMetals}
            landUse={layers.includes(LANDUSE_LAYER)} landUseHidden={(settings.map_landuse_hidden ?? "").split(",").filter(Boolean)}
            focus={focus} setFocus={setFocus} setPreview={setPreview} notes={Object.values(notes).filter(Boolean)} />
        )}
        {(Object.keys(liveState).length > 0 || layers.includes("routes_flown")) && (
          <div className="map-live" role="status" aria-live="polite">
            {layers.includes("routes_flown") && hydrated && <RoutesBar />}
            {Object.entries(liveState).map(([id, s]) => {
              const name = LIVE_NAME[id] ?? LAYER_STYLE[id]?.legend ?? id;
              const ago = s.at ? Math.round((Date.now() - s.at) / 1000) : null;
              const when = ago == null ? "" : ago < 10 ? "just now" : ago < 90 ? `${ago} s ago` : `${Math.round(ago / 60)} min ago`;
              const stale = ago != null && ago > s.every * 3;
              const waited = s.loading && s.since ? Math.round((Date.now() - s.since) / 1000) : 0;
              return (
                <span key={id} className={`${s.error || stale ? "bad" : ""}${mapKey?.onCounts ? " can-open" : ""}`}
                  title={(s.error ?? `Asked again every ${s.every} s while this tab is open`) + (mapKey?.onCounts ? ". Click for the table in a new panel." : "")}
                  {...(mapKey?.onCounts ? { role: "button", tabIndex: 0, onClick: () => mapKey.onCounts!(id),
                    onKeyDown: (e: React.KeyboardEvent) => { if (e.key === "Enter") mapKey.onCounts!(id); } } : {})}>
                  {s.loading ? <i className="spin" /> : !s.error && !stale ? <i className="ok" /> : null}
                  {s.loading && s.at == null ? `${name}: loading…`
                    : s.error ? `${name}: ${s.error.length > 90 ? `${s.error.slice(0, 90)}…` : s.error}`
                    : `${name}: ${(s.count ?? 0).toLocaleString()} in view, ${s.loading ? `updating…${waited >= 10 ? ` (${waited} s)` : ""}` : `updated ${when}`}${stale ? ` (last answer ${when})` : ""}`}
                  {(s.error || stale) && askNow.current[id] && (
                    <button type="button" className="link small live-retry" title="Ask the server again now"
                      onClick={(e) => { e.stopPropagation(); askNow.current[id]?.(); }}>Try again</button>)}
                </span>);
            })}
            {(layers.includes("live_planes") || layers.includes("live_military")) && hydrated && (
              <PlaneColourKey by={settings.plane_colour_by ?? "kind"} set={(v) => saveSettings({ plane_colour_by: v })} />
            )}
          </div>
        )}
        {layers.includes("live_cameras") && (
          <CameraWall onGo={(lng, lat) => map.current?.flyTo({ center: [lng, lat], zoom: Math.max(map.current.getZoom(), 12) })} />
        )}
        {full?.kind === "ship" && <ShipCard id={full.id} onClose={() => setFull(null)} />}
        {full?.kind === "plane" && <PlaneCard id={full.id} plane={full.plane} onClose={() => setFull(null)} />}
        {info && (
          <div className="map-info" role="dialog" aria-label={info.title}>
            <div className="row">{info.badges && <span style={{ display: "inline-flex", alignItems: "center" }}>
                <PlaneFlag code={info.badges.flag} title={info.badges.country} /><AirlineLogo code={info.badges.airline} size={22} /></span>}
              <b>{info.title}</b><span className="spacer" />
              {info.detail && <button className="small" onClick={() => setFull(info.detail ?? null)} title="Everything about it: size, containers, where it fits, schedule, owner, flights">Details</button>}
              <button className="close-x" onClick={() => setInfo(null)} aria-label="Close" title="Close">×</button></div>
            {info.loading ? <p className="small muted">Loading…</p> : (
              <>
                {info.camera && <CameraView key={String(info.camera.id)} cam={info.camera} wallButton />}
                {info.image && (
                  <figure className="map-photo">
                    <Expandable title={info.title} extra={info.lines?.join(" · ")}>{(big) => (
                      <a href={info.image!.href ?? info.image!.src} target="_blank" rel="noreferrer">
                        <img className={big ? "media-big" : undefined} src={big ? info.image!.big ?? info.image!.src : info.image!.src} alt={info.title} loading="lazy" referrerPolicy="no-referrer" /></a>)}
                    </Expandable>
                    {info.image.caption && <figcaption className="small muted">{info.image.caption}</figcaption>}
                  </figure>)}
                {info.radio && <RadioPlayer key={info.radio.id} station={info.radio} />}
                {info.photo && <PlanePhotos id={info.photo.id} reg={info.photo.reg} max={1} height={120} />}
                {info.route && <RouteCard a={info.route.a} b={info.route.b} />}
                {info.airport && <AirportRoutesCard code={info.airport}
                  onRoute={(a, b, title) => setInfo({ layer: "routes_flown", title, route: { a, b } })} />}
                {info.port && <PortCard key={`${info.layer}:${String(info.port.p.id ?? info.title)}`} layer={info.layer} p={info.port.p} at={info.port.at} />}
                {info.airportCard && <AirportCard key={String(info.airportCard.p.icao ?? info.title)} p={info.airportCard.p} at={info.airportCard.at} />}
                {info.city && <CityCard key={info.city} id={info.city} />}
                {info.chokepoint && <ChokepointCard key={info.chokepoint.id} id={info.chokepoint.id} name={info.chokepoint.name} />}
                {info.historic && <HistoricCard id={info.historic} year={historyYear} onOutline={(g) => drawJourney.current(g ? outlinePath(g) : null)} />}
                {(info.lines ?? []).filter(Boolean).map((l) => <p key={l} className="small" style={{ margin: "2px 0" }}>{l}</p>)}
                {info.profile && <FlightProfile rows={info.profile.rows} from={info.profile.from} />}
                {info.site && <SiteCard key={`site:${info.layer}:${info.site.at.lat}:${info.site.at.lng}`} layer={info.layer} at={info.site.at} name={info.site.name} />}
                {info.history && <PlaceHistory layer={info.layer} p={info.history.p} at={info.history.at} />}
                {info.dot && <DotCard key={`dot:${info.layer}:${info.dot.at.lat}:${info.dot.at.lng}`} layer={info.layer} at={info.dot.at} name={info.dot.name} built={info.dot.built} when={info.dot.when} size={info.dot.size} />}
                {info.planeNote && <PlaneNote key={`plane:${info.title}`} callsign={info.planeNote.callsign} dest={info.planeNote.dest} />}
                {info.nextPort && <NextPortNote key={`next:${info.title}`} lat={info.nextPort.lat} lon={info.nextPort.lon} name={info.nextPort.name} shipId={info.nextPort.ship} />}
                {info.split?.length ? (
                  <table className="small"><thead><tr><th>Country</th><th>Of the basin</th><th>Of the country</th><th>People (rough)</th></tr></thead>
                    <tbody>{info.split.map((x) => (
                      <tr key={x.id}><td><a href={`/entity/${x.id}`}>{x.name}</a></td><td>{pct(x.share)}</td><td>{pct(x.of_country)}</td>
                        <td>{x.people != null ? compact(x.people) : "…"}</td></tr>))}</tbody></table>
                ) : info.countries?.length ? (
                  <p className="small" style={{ margin: "4px 0" }}>{info.layer === "chokepoints" ? "On its shores" : "Countries it reaches"} (outlined):{" "}
                    {info.countries.map((c, i) => <span key={c.id}>{i ? ", " : ""}<a href={`/entity/${c.id}`}>{c.name}</a></span>)}</p>
                ) : null}
                {info.links?.length ? (
                  <div className="small" style={{ marginTop: 4 }}>{info.links.every((l) => l.href.startsWith("/"))
                    ? <b>Details</b> : <><b>Look closer</b> <span className="muted">(opens in a new tab)</span></>}
                    <ul className="plain" style={{ margin: "2px 0 0", paddingLeft: 16 }}>
                      {info.links.map((l) => <li key={l.href}>{l.href.startsWith("/") ? <a href={l.href} title={l.hint}>{l.label}</a>
                        : <a href={l.href} target="_blank" rel="noreferrer" title={l.hint}>{l.label}</a>}</li>)}
                    </ul></div>
                ) : null}
              </>
            )}
          </div>
        )}
      </div>
      {detailNote && (
        <p className="caption" role="status">{detailNote}{" "}
          <button className="link small" onClick={() => setDetailTry((n) => n + 1)}>Try again</button></p>
      )}
      {!mapKey && Object.values(notes).some(Boolean) && <p className="caption">{Object.values(notes).filter(Boolean).join(" · ")}</p>}
      {!mapKey && !hideScale && <Legend scale={scale} unit={unit} />}
      {!mapKey && (layers.length > 0 || legend.length > 0) && (
        <div className="legend overlays" aria-label="Map layers">
          {legend.map((l, i) => (
            <span key={`${i}-${l.label}`} className="step">
              <i className={l.shape === "dot" ? "dot" : l.shape === "ring" ? "dot ring" : "outline"}
                style={l.shape === "dot" ? { background: l.color } : { borderColor: l.color }} />
              {l.label}
            </span>
          ))}
          {layers.filter((id) => LAYER_STYLE[id]).map((id) => (
            <span key={id} className="step">
              <i className={LAYER_STYLE[id].dot ? "dot" : id === "power_sites" ? "outline" : "line"} style={hydrated ? { background: LAYER_STYLE[id].swatch(), borderColor: LAYER_STYLE[id].swatch() } : undefined} />
              {LAYER_STYLE[id].legend}
            </span>
          ))}
          {layers.filter((id) => MAP_SITES[id]).map((id) => (
            <span key={id} className="step" title="Outlines read from the map detail; zoom in to about a region to see them">
              <i className="outline" style={{ borderColor: MAP_SITES[id].color }} />
              {MAP_LAYERS.find((x) => x.id === id)?.label.replace(" (from the map)", "")}
            </span>
          ))}
          {(layers.includes("power_plants") || layers.includes("power_sites")) && (
            <span className="fuel-key" title="Kind of power plant: the dots and the grounds">
              {FUEL_COLOURS.map(([f, c]) => <span key={f} className="step"><i className={layers.includes("power_sites") ? "outline" : "dot"}
                style={layers.includes("power_sites") ? { background: c, borderColor: c } : { background: c }} />{f}</span>)}
            </span>
          )}
          {(layers.includes("big_fields") || layers.includes("field_outlines")) && (
            <span className="fuel-key" title="Oil and gas fields: mainly oil, mainly gas, or both">
              {FIELD_KINDS.map(([k, n, c]) => <span key={k} className="step"><i className="dot" style={{ background: c }} />{n}</span>)}
            </span>
          )}
          {layers.includes("steel_plants") && (
            <span className="fuel-key" title="How each steel plant makes its steel">
              {STEEL_ROUTES.map(([k, n, c]) => <span key={k} className="step"><i className="dot" style={{ background: c }} />{n}</span>)}
            </span>
          )}
        </div>
      )}
      {overlays.map((o) => { const target = els.get(o.key); return target ? createPortal(o.node, target, o.key) : null; })}
    </div>
  );
}


type GeoCard = {
  layer: string; id: string; name: string | null; props: Record<string, unknown>; countries: { id: string; name: string }[];
  split?: { id: string; name: string; share: number; of_country: number | null; people: number | null }[]; people?: number | null;
  cut?: { id: string; name: string; left: number }[] | null; // cables and pipelines: what each country has left if it were cut
};
// Dot layers whose click opens a small card with links to the layer's Details page (cities keep
// their click through to the city page).
const DOT_DETAILS = new Set([...DETAIL_LAYERS].filter((k) => !["major_cities", "city_stress", "conflict_events", "chokepoints", "cables",
  "gas_pipelines", "oil_pipelines", "street_trees"].includes(k) && !LAYER_STYLE[k]?.click));
const PORT_LAYERS = new Set(["ports", "port_pressure", "ports_all"]);
const hoverLines = (html: string) => html.split(/<br\s*\/?>/i).map((x) => x.replace(/<[^>]+>/g, "").replace(/&#(\d+);/g, (_, n) => String.fromCharCode(+n)).trim())
  .filter(Boolean);
function detailLinks(layer: string, p: Record<string, unknown>): { label: string; href: string; hint: string }[] {
  const many = layerName(layer);
  const c = String(p.countries ?? p.country ?? "").split(",")[0].trim();
  const iso = /^[A-Z]{3}$/.test(c) ? c : "";
  return [
    ...(iso ? [{ label: `All ${many.toLowerCase()} in ${iso}`, href: detailsHref(layer, iso), hint: "This country's list, biggest first" }] : []),
    { label: `${many}: by country`, href: detailsHref(layer), hint: "Counts by country, per million people, sizes and every item" },
  ];
}


type FeatureInfo = {
  layer: string; title: string; loading?: boolean; lines?: string[]; countries?: { id: string; name: string }[];
  split?: GeoCard["split"]; links?: { label: string; href: string; hint: string }[]; camera?: CameraProps;
  history?: { p: Record<string, unknown>; at: { lng: number; lat: number } };
  port?: { p: Record<string, unknown>; at: { lng: number; lat: number } }; // a clicked port: its full card (MapCards)
  chokepoint?: { id: string; name: string }; // a clicked chokepoint: its card
  airportCard?: { p: Record<string, unknown>; at: { lng: number; lat: number } }; // a clicked airport (Airports layer): its card
  site?: { at: { lng: number; lat: number }; name?: string }; // a big mine or field: its picture, output chart, shares and what is near (SiteCard)
  dot?: { at: { lng: number; lat: number }; name?: string; built?: unknown; when?: string; size?: number }; // a clicked dot of a counted layer: its place in its country (DotCard)
  city?: string; // a clicked city dot: its short card (Settings: City dots open a short card)
  planeNote?: { callsign: string | null; dest: { lat: number; lon: number; name: string | null } | null }; // a clicked plane: lateness before, weather where it lands
  nextPort?: { lat: number; lon: number; name: string | null; ship: string }; // a clicked ship: the port it is heading to
  detail?: { kind: "ship" | "plane"; id: string; plane?: Plane }; // the Details button opens the full card
  photo?: { id: string; reg?: string | null }; // a clicked plane's photos
  badges?: { flag?: string | null; country?: string | null; airline?: string | null; airlineName?: string | null }; // a plane's flag and airline logo
  profile?: { rows: [number, number | null, number | null][]; from?: string | null }; // a plane's height and speed this journey
  historic?: string; // a clicked castle or historic place: its own card
  route?: { a: string; b: string }; // a clicked route flown
  airport?: string; // a clicked airport on Routes flown: where its flights go
  image?: { src: string; big?: string; href?: string; caption?: string }; // a street photo or a wildlife sighting's picture (big: a larger copy for the Bigger view)
  radio?: RadioStation; // a clicked radio station: its player (never plays by itself)
};
const pct = (v: number | null | undefined) => (typeof v === "number" ? `${(v * 100).toFixed(v < 0.1 ? 1 : 0)}%` : "…");
const n0 = (v: unknown) => (typeof v === "number" ? v.toLocaleString(undefined, { maximumFractionDigits: 0 }) : null);

// A clicked feature's card: a few lines about it, and its countries.
function cardOf(layer: string, d: GeoCard): FeatureInfo {
  const p = d.props ?? {};
  const lines: string[] = [];
  if (layer === "basins") {
    lines.push(`${n0(p.area)} km² of land drains to it${typeof p.flow === "number" ? `; about ${n0(p.flow)} m³ of water a second leaves it` : ""}.`);
    if (d.people) lines.push(`Roughly ${compact(d.people)} people live in it (each country's people shared by the share of its land in the basin).`);
    if (p.transboundary) lines.push("Shared by several countries: what one does upstream, the next one feels.");
    if (p.endorheic) lines.push("Drains to an inland lake or sea, not the ocean.");
  } else if (layer === "cables") {
    if (p.rfs) lines.push(`In service from ${p.rfs}${p.planned ? " (planned)" : ""}.`);
    if (p.length) lines.push(`Length ${p.length}.`);
    if (p.owners) lines.push(`Owners: ${p.owners}.`);
  } else if (layer === "gas_pipelines" || layer === "oil_pipelines") {
    if (p.status) lines.push(`Status: ${p.status}${p.start ? `, from ${p.start}` : ""}.`);
    if (typeof p.capacity === "number") lines.push(`Capacity ${p.capacity} ${p.capacity_unit ?? (layer === "gas_pipelines" ? "bcm a year" : "")}.`);
    if (typeof p.length_km === "number") lines.push(`${n0(p.length_km)} km long.`);
    if (p.owner) lines.push(`Owner: ${p.owner}.`);
  } else if (layer === "rivers") {
    if (typeof p.flow === "number") lines.push(`About ${p.flow < 10 ? p.flow : n0(p.flow)} m³ of water a second where this stretch ends; ${n0(p.length)} km in this stretch.`);
    lines.push("Shapes: HydroRIVERS; names: Natural Earth, where the river runs along one of its named rivers.");
  } else if (layer === "waterways") {
    if (p.to) lines.push(`Ships use it as far as ${p.to}.`);
    if (p.cemt) lines.push(`European class ${p.cemt} (V and up take big barges and push convoys).`);
    if (p.source) lines.push(`From ${p.source}.`);
  }
  if ((layer === "cables" || layer === "gas_pipelines" || layer === "oil_pipelines") && d.cut?.length) {
    const thing = layer === "cables" ? "cables" : "pipelines of this kind";
    const none = d.cut.filter((c) => c.left === 0).map((c) => c.name), some = d.cut.filter((c) => c.left > 0);
    if (layer === "cables") {
      const age = typeof p.rfs === "number" || typeof p.rfs === "string" ? new Date().getFullYear() - parseInt(String(p.rfs).slice(0, 4), 10) : NaN;
      if (Number.isFinite(age) && age > 0) lines.push(`${age} years in service; cables are built to last about 25.`);
    }
    lines.push(`If it were cut: ${none.length ? `${none.join(", ")} would have no other ${thing}` : `every country it reaches has other ${thing}`}${
      some.length ? `; ${some.slice(0, 5).map((c) => `${c.name} ${c.left} left`).join(", ")}${some.length > 5 ? "…" : ""}` : ""}.`);
  }
  const title = layer === "rivers" ? (d.name ? `${d.name} (river)` : "River") : d.name ?? (layer === "basins" ? "River basin" : "Feature");
  const cut = layer === "cables" || layer === "gas_pipelines" || layer === "oil_pipelines"
    ? [{ label: "What if it were cut?", hint: "Transport > What if it's cut: what each country has left", href: `/transport?tab=whatif&kind=${layer}&id=${encodeURIComponent(d.id ?? "")}` }] : undefined;
  return { layer, title, lines, countries: d.countries, split: d.split, links: cut };
}

// A place's outline read straight from OpenStreetMap, drawn like a journey's path (its rings as lines).
function outlinePath(g: GeoJSON.Geometry): GeoJSON.FeatureCollection {
  const rings = g.type === "Polygon" ? g.coordinates : g.type === "MultiPolygon" ? g.coordinates.flat() : [];
  return { type: "FeatureCollection", features: rings.map((r) => ({ type: "Feature", properties: { part: "path" },
    geometry: { type: "LineString", coordinates: r } })) };
}


// ----------------------------------------------------------------------------- hexagons for crowded dot layers
const HEX_FROM = 2000;
const NO_HEX = new Set(["people_dots", "pop_grid"]); // the dots are the point of these layers
const hexHidden = new WeakMap<maplibregl.Map, Map<string, unknown>>(); // dot layers hidden under hexagons: their opacity before
function dropHexes(m: maplibregl.Map, id: string) {
  const hid = `hx-${id}`;
  if (m.getLayer(`${hid}-n`)) m.removeLayer(`${hid}-n`);
  if (m.getLayer(hid)) m.removeLayer(hid);
  if (m.getSource(hid)) m.removeSource(hid);
  const lid = `ov-${id}`;
  const hidden = hexHidden.get(m);
  if (hidden?.has(lid)) {
    if (m.getLayer(lid)?.type === "circle") {
      m.setPaintProperty(lid, "circle-opacity", hidden.get(lid) as never);
      m.setPaintProperty(lid, "circle-stroke-opacity", 1);
    }
    hidden.delete(lid);
  }
}
// Hexagons from pale yellow (least) to deep red (most), by t from lib/hexbin scaleHexes; light labels on the dark ones.
const HEX_RAMP = ["#fff1b8", "#fdcc6b", "#f78f3a", "#de4c25", "#a91d1d", "#650d14"];
const hexFill = (): ExpressionSpecification => ["interpolate", ["linear"], ["coalesce", ["get", "t"], 0],
  ...HEX_RAMP.flatMap((c, i) => [i / (HEX_RAMP.length - 1), c])] as unknown as ExpressionSpecification;

function putHexes(m: maplibregl.Map, id: string, hexes: Hex[]) {
  const hid = `hx-${id}`;
  const fc: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: hexes };
  const src = m.getSource(hid) as GeoJSONSource | undefined;
  if (src) src.setData(fc);
  else {
    m.addSource(hid, { type: "geojson", data: fc });
    m.addLayer({ id: hid, type: "fill", source: hid, paint: {
      "fill-color": hexFill(), "fill-outline-color": "#ffffff", "fill-opacity": 0.82 } }, "hover");
    m.addLayer({ id: `${hid}-n`, type: "symbol", source: hid, layout: { "text-field": ["get", "label"], "text-font": LABEL_FONT, "text-size": 11, "text-allow-overlap": false },
      paint: { "text-color": ["case", [">", ["coalesce", ["get", "t"], 0], 0.62], "#ffffff", "#2b1a10"],
        "text-halo-color": ["case", [">", ["coalesce", ["get", "t"], 0], 0.62], "rgba(60,10,10,0.6)", "rgba(255,255,255,0.7)"], "text-halo-width": 1 } }, "hover");
  }
  const lid = `ov-${id}`;
  let hidden = hexHidden.get(m);
  if (!hidden) { hidden = new Map(); hexHidden.set(m, hidden); }
  if (!hidden.has(lid)) {
    hidden.set(lid, m.getPaintProperty(lid, "circle-opacity") ?? 0.85);
    m.setPaintProperty(lid, "circle-opacity", 0);
    m.setPaintProperty(lid, "circle-stroke-opacity", 0);
  }
}
