import { get } from "@/lib/api";

// The Connections page (Explore > Connections): the whole web of data areas, one thing with
// everything it touches, and a search that answers with the web. API: /connections*.

export type CxDepth = { n: number; what: string; more?: string };
export type CxLinkRef = { name: string; href: string };
export type CxArea = {
  id: string; name: string; figures: number; shown: number; examples: string[]; projections: number;
  pages: CxLinkRef[]; models: CxLinkRef[];
};
export type CxAreas = {
  areas: CxArea[]; links: { a: string; b: string; n: number }[]; depth: CxDepth[]; min_countries: number;
  scan: { finished_at?: string; indicators?: number; pairs_tested?: number; pairs_kept?: number } | null;
};
export type CxItem = { id: string; kind: string; name: string; detail: string; href: string; why?: string; links?: number };
export type CxMove = CxItem & {
  r: number | null; lead: "this first" | "it first" | "both ways" | null; lag: number | null; countries: number | null;
  labels: string[]; pair_href: string;
};
export type CxForecast = {
  id: string; name: string; what: string; role: string; note: string; scored: boolean; href: string;
  items: { title: string; url: string | null; site: string; chance: number | null; closes: string | null }[];
};
export type CxNews = { date: string; headline: string; url: string | null; outlet: string; tone?: string; entities: string[] };
export type CxThing = {
  id: string; kind: string; kind_name: string; name: string; detail: string; href: string; area?: string; unit?: string;
  groups: { kind: string; label: string; total: number; items: CxItem[] }[];
  moves: CxMove[]; moves_total: number;
  effects: { kind: string; name: string; effect: number | null; unit: string | null; n: number | null; href: string }[];
  forecasts: CxForecast[]; news: CxNews[];
  area_links?: { id: string; name: string; n: number; href: string }[];
  counts: { links: number; effects: number; forecasts: number; news: number; places: number };
};
export type CxSearch = { q: string; total: number; groups: { kind: string; label: string; total: number; items: CxItem[] }[] };

// Asked once more after a short wait when the first ask fails: the first visit after a refresh puts
// the web together (a second or two), and a dropped connection then should not leave the page empty.
function again<T>(ask: () => Promise<T>): Promise<T> {
  return ask().catch(() => new Promise<T>((ok, bad) => setTimeout(() => ask().then(ok, bad), 800)));
}

export const cxApi = {
  areas: (allLinks = false) => again(() => get<CxAreas>("/connections", { all_links: allLinks ? "true" : undefined })),
  thing: (id: string, allLinks = false) => again(() => get<CxThing>("/connections/thing", { id, all_links: allLinks ? "true" : undefined })),
  search: (q: string) => again(() => get<CxSearch>("/connections/search", { q, per_kind: 12 })),
};

// Colours per kind of thing, from the page's series colours, so a kind looks the same on every board.
export const KIND_COLOUR: Record<string, string> = {
  indicator: "var(--series-1)", source: "var(--muted)", area: "var(--series-1)", topic: "var(--series-3)",
  sector: "var(--series-4)", page: "var(--series-7)", story: "var(--series-7)", episode: "var(--series-2)",
  invention: "var(--series-6)", future: "var(--series-6)", layer: "var(--series-5)", model: "var(--series-8)", event: "var(--series-2)",
};

// "Connections" link for a thing's own page (indicator, sector, topic...).
export const connectionsHref = (id: string) => `/connections?id=${encodeURIComponent(id)}`;
