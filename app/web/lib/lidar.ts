// Laser surveys (LiDAR) of New Zealand from LINZ: what is available, what was worked out for a zone or a
// ready-made place (every survey's trees, ground and buildings, and the changes between surveys), and map tiles.

import { get, send } from "@/lib/api";

export type LidarKind = "zone" | "place";
export type SurveyFigures = {
  cover: number; ha: number;
  ground?: { low_m: number; high_m: number; middle_m: number };
  slope?: Record<string, number>; slope_middle_deg?: number; low?: Record<string, number>;
  bands?: Record<string, number>; trees_share?: number; trees_ha?: number; tree_height_m?: number; tree_top_m?: number; canopy_share?: number;
  buildings?: { count: number; ha: number; volume_m3: number; middle_height_m: number | null; over_10m: number; over_25m: number };
  roofs?: { sloped_ha: number; north: number; east: number; south: number; west: number };
  hedges?: { count: number; km: number };
};
export type LidarSurvey = { key: string; title: string; years: string; start: string; end: string; mid: number; who: string[]; made_by: string[];
  trees: boolean; figures: SurveyFigures; files: Record<string, string>; failed: number };
export type LidarPatch = { letter: string; kind: string; label: string; ha: number; m3?: number; slope_deg?: number; depth_m?: number; lon: number; lat: number };
export type PairFigures = { cover: number; years: number; offset_m?: number; moved?: string; fell_ha?: number; rose_ha?: number; fell_m3?: number; rose_m3?: number;
  trees_lost_ha?: number; trees_new_ha?: number; growth_m?: number; growth_m_year?: number; buildings_new?: number; buildings_gone?: number; patch_counts?: Record<string, number> };
export type LidarPair = { id: string; a: string; b: string; a_years: string; b_years: string; whole_span: boolean; figures: PairFigures;
  patches: LidarPatch[]; buildings: LidarPatch[]; files: Record<string, string> };
export type LidarJob = { state: "waiting" | "running" | "done" | "error"; step?: string; done?: number; total?: number; error?: string; started?: string };
export type LidarResult = {
  state: "none" | "waiting" | "running" | "done" | "error"; in_nz: boolean; job: LidarJob | null;
  place: { id: string; name: string; bbox: number[] }; kind?: LidarKind; worked_out?: string; cell_m?: number; grid?: number[]; corners?: number[][];
  attribution?: string; surveys?: LidarSurvey[]; pairs?: LidarPair[]; notes?: string[];
  available?: { key: string; title: string; years: string; trees: boolean }[]; new_surveys?: string[];
};
export type LidarHere = { lon: number; lat: number; in_nz: boolean; note?: string; with_trees?: number;
  surveys: { key: string; title: string; years: string; start: string; trees: boolean; region: string; who: string }[];
  ready: { kind: LidarKind; id: string; name: string }[] };
export type LidarRegion = { region: string; count: number; first: string | null; last: string | null;
  surveys: { key: string; title: string; years: string; start: string; trees: boolean; bbox: number[]; who: string[] }[] };
export type LidarPlace = { id: string; name: string; bbox: number[]; state: string; surveys: number; available: number | null; years: string[];
  newest: { years: string; trees_share?: number; canopy_share?: number; buildings?: number | null } | null };
export type LidarStatus = { state: string; error: string | null; checked: string | null; surveys: number; with_trees: number; on: boolean; kept_bytes: number;
  attribution: string; jobs: ({ key: string } & LidarJob)[] };

export const lidarStatus = () => get<LidarStatus>("/lidar/status");
export const lidarRegions = () => get<{ regions: LidarRegion[]; checked?: string; note?: string }>("/lidar/regions");
export const lidarHere = (lon: number, lat: number) => get<LidarHere>("/lidar/here", { lon, lat });
export const lidarPlaces = () => get<{ places: LidarPlace[]; on: boolean }>("/lidar/places");
export const lidarResult = (kind: LidarKind, id: string) => get<LidarResult>(`/lidar/${kind}/${encodeURIComponent(id)}`);
export const lidarWork = (kind: LidarKind, id: string) => send<{ started: boolean; job: LidarJob | null }>("POST", `/lidar/${kind}/${encodeURIComponent(id)}/work`);
export const lidarFile = (kind: LidarKind, id: string, name: string) => `/api/v1/lidar/${kind}/${encodeURIComponent(id)}/file?name=${encodeURIComponent(name)}`;

const origin = () => (typeof location !== "undefined" ? location.origin : "");
export type LidarLook = "trees" | "relief" | "trees_change" | "ground_change";
export const lidarTiles = (look: LidarLook, when: string) => `${origin()}/api/v1/lidar/tiles/${look}/{z}/{x}/{y}.png?t=${encodeURIComponent(when || "newest")}`;
export const LIDAR_ATTRIBUTION = "LiDAR heights: Toitū Te Whenua LINZ and the councils that paid for each survey (CC BY 4.0)";
export const LIDAR_MINZOOM = 12;

// Kept in step with worldmodel_contract/lidar.py.
export const BANDS: [string, string, string][] = [
  ["bare", "Under 0.5 m (grass, crops, bare)", "#ebe8de"], ["low", "0.5-2 m (scrub, low bush, crops)", "#e6eec8"],
  ["small", "2-5 m (young trees, tall scrub)", "#d6e6aa"], ["mid", "5-15 m (trees)", "#96c86e"],
  ["tall", "15-30 m (tall trees)", "#469646"], ["giant", "Over 30 m (very tall trees)", "#145a28"]];
export const SLOPE_COLOURS = ["#f1f3f5", "#ffe8a1", "#ffc078", "#f76707", "#a61e4d"];
export const LOW_BANDS: [string, string][] = [["1", "#08306b"], ["2", "#2171b5"], ["3", "#6baed6"], ["5", "#c6dbef"]];
export const PATCH_COLOUR: Record<string, string> = {
  slip: "#c92a2a", debris: "#e67700", dug: "#862e9c", filled: "#1971c2", cut_ground: "#a61e4d", trees_cut: "#d9480f", trees_new: "#2b8a3e",
  building_new: "#5f3dc4", building_gone: "#868e96" };

export type LidarView = "trees" | "relief" | "slope" | "low" | "buildings";
export const VIEWS: [LidarView, string, string][] = [
  ["trees", "Tree height", "Everything standing on the ground (top surface minus bare ground), coloured by height; flat-topped buildings purple-grey"],
  ["relief", "Shaded ground", "The bare ground lit from four sides, trees and buildings taken off: shows old earthworks, pā terraces, ditches, old river channels and slips"],
  ["slope", "Steepness", "How steep the ground is: yellow gentle to dark red over 35°"],
  ["low", "Low ground", "Ground within 1, 2, 3 and 5 m of mean sea level (NZVD2016): what a higher sea or a flood would reach first"],
  ["buildings", "Buildings", "Likely buildings (2.5 m or more with a smooth top), darker when taller"]];
export const VIEW_KEY: Record<LidarView, [string, string][]> = {
  trees: BANDS.slice(1).map(([, l, c]) => [l, c] as [string, string]).concat([["Likely buildings", "#786e96"]]),
  relief: [["Shaded bare ground", "#9e9e9e"]],
  slope: [["Gentle (5-15°)", SLOPE_COLOURS[1]], ["Moderate (15-25°)", SLOPE_COLOURS[2]], ["Steep (25-35°)", SLOPE_COLOURS[3]], ["Very steep (over 35°)", SLOPE_COLOURS[4]]],
  low: LOW_BANDS.map(([m, c]) => [`Within ${m} m of the sea`, c] as [string, string]),
  buildings: [["Under 10 m", "#b197fc"], ["10-25 m", "#7048e8"], ["25-60 m", "#4c1d95"], ["Over 60 m", "#1e0b4b"]],
};
export const CHANGE_KEY: Record<"trees_change" | "ground_change", [string, string][]> = {
  trees_change: [["Trees both times", "#aacda0"], ["Trees cut or fallen (over 5 m, now under 2 m)", "#cd2828"], ["New trees (under 2 m, now over 5 m)", "#2878dc"]],
  ground_change: [["Ground fell 0.5 m or more (darker: more)", "#c92a2a"], ["Ground rose 0.5 m or more", "#1971c2"], ["Possible new building", "#5f3dc4"]],
};

export const pct = (v: number | undefined | null, d = 0) => (v == null ? "–" : `${(v * 100).toFixed(d)}%`);
export const num = (v: number | undefined | null, d = 0) => (v == null ? "–" : v.toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: d }));
export const m3 = (v: number | undefined | null) => (v == null ? "–" : v >= 1e6 ? `${(v / 1e6).toFixed(1)} million m³` : `${Math.round(v).toLocaleString()} m³`);
