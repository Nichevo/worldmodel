// The main map's Crops and animals layer: where crops are grown and farm animals kept, in squares of
// about 10 km (MapSPAM 2020 crop land, FAO Gridded Livestock of the World 4, 2020), drawn as map tiles by
// the local API. A panel keeps its choices in the URL (panel field fa): what to show, the picked crops
// and animals, and how to shade.

import { get } from "@/lib/api";

export const FARM_LETTER = "Ú";
export type FarmMode = "pick" | "crops" | "animals";
export type FarmShade = "share" | "flat";
export type FarmOptions = { mode: FarmMode; items: string[]; shade: FarmShade };
export const FARM_DEFAULT: FarmOptions = { mode: "pick", items: ["coffee", "cattle", "maize"], shade: "share" };
// Picked things are coloured by pick order from this strong set (the same as the API's crops.PICK_COLOURS).
export const PICK_COLOURS = ["#0072b2", "#e69f00", "#009e73", "#d55e00", "#cc79a7", "#56b4e9", "#6a3d9a", "#b8860b"];
export const FARM_MAX_PICK = PICK_COLOURS.length;
// Panel token: "<mode>:<item>+<item>...:<shade>" with mode p, c or a and shade s or f, trailing defaults dropped
// ("" = all defaults; "c" = top crop; "p:wheat+sheep" = wheat against sheep).
export const FARM_RE = /^[pca]?(:([a-z_]{1,24}(\+[a-z_]{1,24}){0,7})?(:[sf]?)?)?$/;
const MODE_LETTER: Record<FarmMode, string> = { pick: "p", crops: "c", animals: "a" };

export function farmOptions(token: string): FarmOptions {
  const [m, items, shade] = (FARM_RE.test(token) ? token : "").split(":");
  return {
    mode: m === "c" ? "crops" : m === "a" ? "animals" : "pick",
    items: items ? items.split("+").slice(0, FARM_MAX_PICK) : FARM_DEFAULT.items,
    shade: shade === "f" ? "flat" : "share",
  };
}

export function farmToken(o: FarmOptions): string {
  const same = o.items.join("+") === FARM_DEFAULT.items.join("+");
  const parts = [o.mode === "pick" ? "" : MODE_LETTER[o.mode], same ? "" : o.items.join("+"), o.shade === "share" ? "" : "f"];
  while (parts.length && parts[parts.length - 1] === "") parts.pop();
  return parts.join(":");
}

export function farmTiles(o: FarmOptions, vintage?: string | null): string {
  const origin = typeof location !== "undefined" ? location.origin : "";
  const q = new URLSearchParams({ mode: o.mode, shade: o.shade });
  if (vintage) q.set("v", vintage); // new tiles after a refresh, not the browser's kept ones
  if (o.mode === "pick") q.set("items", o.items.join(","));
  return `${origin}/api/v1/farm/tiles/{z}/{x}/{y}.png?${q.toString()}`;
}

export type FarmChoice = { id: string; name: string; colour: string; total: number; livestock_units?: number };
export type FarmChoices = { loaded: boolean; crops: FarmChoice[]; animals: FarmChoice[]; vintage?: string | null; note?: string;
  sources?: { crops: string; animals: string } };
export type FarmRow = { id: string; name: string; colour: string; amount: number; unit: "ha" | "head"; per_km2: number; of_busiest: number | null };
export type FarmSquare = { loaded: boolean; lat?: number; lon?: number; size_deg?: number; km2?: number; crops: FarmRow[]; animals: FarmRow[];
  farmed_share?: number; has_crops?: boolean; has_animals?: boolean; country?: { id: string; name: string } };

let choicesOnce: Promise<FarmChoices> | null = null;
export function farmChoices(): Promise<FarmChoices> {
  choicesOnce ??= get<FarmChoices>("/farm/choices").catch((e) => { choicesOnce = null; throw e; });
  return choicesOnce;
}
export const farmSquare = (lat: number, lon: number) => get<FarmSquare>("/farm/square", { lat: lat.toFixed(4), lon: lon.toFixed(4) });

// The key's rows: the picked things, or (top crop / top animal) the ones with most land or head worldwide.
export function farmLegend(o: FarmOptions, c: FarmChoices | null): { label: string; color: string }[] {
  if (!c) return [];
  const all = [...c.crops, ...c.animals];
  if (o.mode === "pick") return o.items.map((id, i) => ({ x: all.find((x) => x.id === id), i })).filter((r) => !!r.x).map(({ x, i }) => ({ label: x!.name, color: PICK_COLOURS[i] }));
  const list = o.mode === "crops" ? c.crops.slice(0, 10) : c.animals;
  return list.map((x) => ({ label: x.name, color: x.colour }));
}

export function farmCaption(o: FarmOptions): string {
  const shade = o.shade === "share" ? " Stronger colour: more of it." : "";
  if (o.mode === "crops") return `Each square coloured by the crop on most of its farmland (MapSPAM 2020, about 10 km squares).${o.shade === "share" ? " Stronger: more of the square farmed." : ""}`;
  if (o.mode === "animals") return `Each square coloured by the farm animal with the most livestock units (a cow counts as about 7 sheep; FAO GLW 4, 2020).${shade}`;
  return `Each square coloured by whichever picked crop or animal is strongest there, each measured against its own busiest places.${shade}`;
}

// "2,000 ha", "7,500 head", "1.2 m head"
export function farmAmount(v: number, unit: string): string {
  const n = v >= 1e6 ? `${(v / 1e6).toFixed(1)} m` : v >= 100 ? Math.round(v).toLocaleString() : String(v);
  return `${n} ${unit === "ha" ? "ha" : "head"}`;
}

// "Crops and animals in view": the area the map shows, summed.
export type FarmViewRow = { id: string; name: string; colour: string; amount: number; unit: "ha" | "head"; of_world: number | null;
  share: number | null; livestock_units?: number };
export type FarmView = { loaded: boolean; box?: number[]; squares_km2?: number; crop_land_ha?: number; livestock_units?: number;
  crop_share_of_area?: number | null; crops: FarmViewRow[]; animals: FarmViewRow[]; has_crops?: boolean; has_animals?: boolean; note?: string };
export const farmView = (box: string) => get<FarmView>("/farm/view", { box });

// The same view year by year (FAOSTAT country figures, each country counted for its part in view).
export type FarmTimeRow = { id: string; name: string; colour: string; unit: "ha" | "head"; values: (number | null)[]; latest: number;
  grid?: Record<string, number>; livestock_units?: number };
export type FarmTime = { loaded: boolean; years: number[]; crops: FarmTimeRow[]; animals: FarmTimeRow[]; grid_year?: number; grid_years?: number[];
  countries?: { id: string; name: string; share: number }[]; note?: string; has_crops?: boolean };
export const farmOverTime = (box: string) => get<FarmTime>("/farm/over-time", { box });
