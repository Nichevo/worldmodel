import type { SectorChoices, SectorMeasureKey, SectorShow } from "@/lib/api";

// Sector figures on the map: ids sec__<item>__<measure>__<show as>, worked out by the API when
// asked for (contract sector_measures.py says what each part means). Item: s_<sector> (every
// stage added up), t_<stage> or h_<HS chapter>.

export const SECTOR_PREFIX = "sec__";
export const ROUTES_LETTER = "?"; // the "Trade routes" map layer (MAP_LAYERS)

export type SectorId = { item: string; kind: "s" | "t" | "h"; key: string; measure: SectorMeasureKey; show: SectorShow };

export const MEASURE_TEXT: Record<SectorMeasureKey, string> = { x: "Exports", m: "Imports", net: "Net", p: "Production" };
export const SHOW_TEXT: Record<SectorShow, string> = {
  world: "Share of world", own: "Share of its own goods {side}", usd: "US dollars", t: "Tonnes", unit: "In its own unit",
  pp: "Per person", chg: "Change over 10 years", ppt: "Price per tonne",
};
export const SHOW_HINT: Partial<Record<SectorShow, string>> = {
  world: "Who dominates it: each country's share of the world total that year",
  own: "Who depends on it: how much of the country's own goods trade it is",
  ppt: "Who sells dear or cheap: US dollars a tonne (value ÷ tonnes); grades and mixes differ",
  chg: "Who is rising or falling: change over the ten years to this one",
};

export const isSector = (id: string | null | undefined): boolean => !!id && id.startsWith(SECTOR_PREFIX);

export function parseSector(id: string | null | undefined): SectorId | null {
  if (!isSector(id)) return null;
  const parts = id!.slice(SECTOR_PREFIX.length).split("__");
  if (parts.length !== 3) return null;
  const [item, measure, show] = parts;
  const kind = item.slice(0, 1) as SectorId["kind"];
  if (!["s", "t", "h"].includes(kind) || item[1] !== "_") return null;
  return { item, kind, key: item.slice(2), measure: measure as SectorMeasureKey, show: show as SectorShow };
}

export const sectorId = (item: string, measure: SectorMeasureKey, show: SectorShow) => `${SECTOR_PREFIX}${item}__${measure}__${show}`;

// The stages an item covers, and whether it has production, from the bar's choices.
function itemStages(c: SectorChoices, item: string): { stages: { id: string; production: boolean }[]; sector: string | null } {
  if (item.startsWith("s_")) {
    const s = c.sectors.find((x) => x.id === item.slice(2));
    return { stages: s?.stages ?? [], sector: s?.id ?? null };
  }
  if (item.startsWith("t_")) {
    for (const s of c.sectors) {
      const st = s.stages.find((x) => x.id === item.slice(2));
      if (st) return { stages: [st], sector: s.id };
    }
  }
  return { stages: [], sector: null };
}

// Measure -> the ways it can be shown (as sector_measures.options): tonnes and price per tonne
// only for one stage or a kind of goods; production only where a stage has it.
export function sectorOptions(c: SectorChoices, item: string): Partial<Record<SectorMeasureKey, SectorShow[]>> {
  const chapter = item.startsWith("h_");
  const { stages } = itemStages(c, item);
  const one = chapter || stages.length === 1;
  const trade: SectorShow[] = ["world", "own", "usd", "pp", "chg", ...(one ? (["t", "ppt"] as SectorShow[]) : [])];
  const out: Partial<Record<SectorMeasureKey, SectorShow[]>> = { x: trade, m: trade, net: ["usd", "pp"] };
  if (!chapter && stages.some((s) => s.production)) out.p = ["world", "unit", "pp", "chg"];
  return out;
}

// Change one part of an id, keeping the rest where it still makes sense.
export function switchSector(c: SectorChoices, id: string, patch: Partial<Pick<SectorId, "item" | "measure" | "show">>): string {
  const cur = parseSector(id)!;
  const item = patch.item ?? cur.item;
  const opts = sectorOptions(c, item);
  const measure = patch.measure && opts[patch.measure] ? patch.measure : opts[cur.measure] ? cur.measure : "x";
  const shows = opts[measure] ?? ["world"];
  const want = patch.show ?? cur.show;
  const show = shows.includes(want) ? want : want === "unit" && shows.includes("usd") ? "usd" : want === "usd" && shows.includes("unit") ? "unit" : shows[0];
  return sectorId(item, measure, show);
}

// The sector an item belongs to (for its page link), or null for a kind of goods.
export function sectorOf(c: SectorChoices | null, item: string): string | null {
  return c ? itemStages(c, item).sector : null;
}

// Net trade and change over ten years go either way, so they take the two-sided colours.
export const sectorDiverging = (id: string): boolean => {
  const p = parseSector(id);
  return !!p && (p.measure === "net" || p.show === "chg");
};

// Routes are drawn for trade measures (the lines are exports, exporter to importer).
export const hasRoutes = (id: string | null | undefined): boolean => {
  const p = parseSector(id);
  return !!p && p.measure !== "p";
};

let choices: Promise<SectorChoices> | null = null;
export function sectorChoices(load: () => Promise<SectorChoices>): Promise<SectorChoices> {
  if (!choices) choices = load().catch((e) => { choices = null; throw e; });
  return choices;
}

// Text for the map's route tooltips, which are HTML.
export const escHtml = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]!));
