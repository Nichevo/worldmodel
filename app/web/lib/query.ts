// The Query page's query (see worldmodel_contract/openquery.py for every field) and its calls.
import { send } from "@/lib/api";

export type Field = { f: string; year?: string; source?: string };
export type Cond = {
  field: Field; op: Op; value?: number | string | string[]; value2?: number; not?: boolean;
  vs?: { avg?: string; median?: string; entity?: string; times?: number };
};
export type AnyCond = Cond | { any: Cond[] };
export type Op = ">" | ">=" | "<" | "<=" | "=" | "!=" | "between" | "in" | "has" | "known" | "top" | "bottom" | "top_pct" | "bottom_pct";
export type Area =
  | { kind: "circle"; lon: number; lat: number; km: number; label?: string }
  | { kind: "box"; w: number; s: number; e: number; n: number; label?: string }
  | { kind: "shape"; points: [number, number][]; label?: string };
export type Spec = {
  v?: number; list: string; level?: string; in: string[]; not_in: string[]; former?: boolean; area?: Area | null;
  where: AnyCond[]; near?: { layer: string; category: string[]; km: number; label?: string } | null;
  group: string[]; totals: string[]; worked: { name: string; a: string; b: string; scale: number }[];
  show: Field[]; sort?: { by: string; desc: boolean } | null; money: { currency: "USD" | "NZD"; prices: "each" | "today" }; limit?: number;
  span?: { from: number | null; to: number | null } | null; // years and events: only these years
};
export type Column = { key: string; label: string; unit?: string; kind: "name" | "entity" | "text" | "num" | "auto"; decimals?: number; money?: boolean };
export type Row = Record<string, unknown> & { _id: string; _entity?: string; _lat?: number | null; _lon?: number | null; _url?: string | null };
export type Result = {
  spec: Spec; columns: Column[]; rows: Row[]; total: number; shown: number; missing: { count: number; names: string[] };
  notes: string[]; sources: string[]; what: { one: string; many: string; kind: string }; title: string;
  area_geojson?: GeoJSON.Feature; change?: { added: string[]; removed: string[]; first: boolean };
};
export type Reading = { spec: Spec; read: { text: string; kind: string; as: string }[]; unused: string[];
  alternatives: Record<string, { id: string; name: string }[]>; ai: boolean };
export type LayerOption = {
  id: string; one: string; many: string; count: number; domain: string; kind: string; note: string; as_of: number | null;
  size: { label: string; unit: string; decimals: number } | null; category: string | null; categories: string[];
  fields: { key: string; label: string }[];
};
export type SavedArea = { id: string; name: string; area: Area; saved_at: string };
export type YourGroup = { entity_id: string; name: string; live: boolean; query_id: string };
export type Options = {
  layers: LayerOption[]; has_cities: boolean; has_regions: boolean; city_figures: { id: string; name: string; unit: string }[];
  areas: SavedArea[]; groups: YourGroup[]; max_rows: number; ai: boolean;
  events: { kinds: { id: string; label: string }[]; fields: { key: string; label: string }[] };
};
export type SavedQuery = {
  id: string; name: string; text: string; spec: Spec; saved_at: string; changed_at: string;
  seen: { at: string; ids: string[]; count: number } | null; group?: { id: string; live: boolean; members: string[] }; alert?: boolean;
};
export type QueryChange = { id: string; rows?: number; what?: string; added?: number | null; removed?: number | null; error?: string };
export type HistoryItem = { hash: string; at: string; text: string; title: string; spec: Spec; rows: number };

async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(`/api/v1${path}`);
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail ?? detail; } catch {}
    throw new Error(String(detail));
  }
  return res.json() as Promise<T>;
}

export const queryApi = {
  options: () => getJson<Options>("/query/options"),
  parse: (text: string) => send<Reading>("POST", "/query/parse", { text }),
  run: (spec: Spec, text = "", remember = true) => send<Result>("POST", "/query/run", { spec, text, remember }),
  csv: async (spec: Spec): Promise<string> => {
    const res = await fetch("/api/v1/query/csv", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ spec }) });
    if (!res.ok) throw new Error(res.statusText);
    return res.text();
  },
  history: () => getJson<HistoryItem[]>("/query/history"),
  saved: () => getJson<SavedQuery[]>("/queries"),
  changes: () => getJson<QueryChange[]>("/queries/changes"),
  save: (q: { name: string; text: string; spec: Spec; group?: { live: boolean } | null }) => send<SavedQuery>("POST", "/queries", q),
  change: (id: string, q: { name: string; text: string; spec: Spec; group?: { live: boolean } | null }) => send<SavedQuery>("PUT", `/queries/${id}`, q),
  drop: (id: string) => send<{ deleted: string }>("DELETE", `/queries/${id}`),
  look: (id: string) => send<Result>("POST", `/queries/${id}/look`),
  alert: (id: string, on: boolean) => send<{ id: string; alert: boolean }>("POST", `/queries/${id}/alert`, { on }),
  areas: () => getJson<SavedArea[]>("/query/areas"),
  saveArea: (name: string, area: Area) => send<SavedArea>("POST", "/query/areas", { name, area }),
  dropArea: (id: string) => send<{ deleted: string }>("DELETE", `/query/areas/${id}`),
};

export const EMPTY: Spec = { list: "countries", in: [], not_in: [], where: [], group: [], totals: [], worked: [], show: [],
  money: { currency: "USD", prices: "each" } };

// The query in the address: base64url JSON, so a query is a link you can keep or send.
export function encodeSpec(spec: Spec): string {
  const lean: Partial<Spec> = { ...spec };
  delete lean.v;
  if (lean.limit === 5000) delete lean.limit;
  const bytes = new TextEncoder().encode(JSON.stringify(lean));
  let bin = "";
  bytes.forEach((b) => { bin += String.fromCharCode(b); });
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export function decodeSpec(s: string | null): Spec | null {
  if (!s) return null;
  try {
    const bin = atob(s.replace(/-/g, "+").replace(/_/g, "/"));
    const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0));
    const got = JSON.parse(new TextDecoder().decode(bytes));
    return got && typeof got === "object" ? { ...EMPTY, ...got } : null;
  } catch {
    return null;
  }
}

export const queryHref = (spec: Spec, text = "", path = "/query") =>
  `${path}?q=${encodeSpec(spec)}${text ? `&t=${encodeURIComponent(text)}` : ""}`;

export const keyOf = (f: Field) => f.f + (f.year && f.year !== "latest" ? `@${f.year}` : "") + (f.source ? `~${f.source}` : "");

export const OP_LABEL: Record<Op, string> = {
  ">": ">", ">=": "≥", "<": "<", "<=": "≤", "=": "=", "!=": "≠", between: "between", in: "is", has: "contains", known: "has a figure",
  top: "top", bottom: "bottom", top_pct: "top %", bottom_pct: "bottom %",
};

// A number for a chip or cell: 40,000; 5.2 m; 1.2 bn; 3.1 trillion.
export function fmtNum(v: number | null | undefined, decimals = 1): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "–";
  const a = Math.abs(v);
  if (a >= 1e12) return `${+(v / 1e12).toFixed(2)} trillion`;
  if (a >= 1e9) return `${+(v / 1e9).toFixed(2)} bn`;
  if (a >= 1e7) return `${+(v / 1e6).toFixed(1)} m`;
  return v.toLocaleString("en", { maximumFractionDigits: a >= 1000 ? 0 : Math.max(0, Math.min(3, decimals)) });
}

// Does typed text look like a question for the Query page, not a country's name? (the Search box's extra line)
export function looksLikeQuery(text: string): boolean {
  const t = text.trim().toLowerCase();
  if (t.split(/\s+/).length < 3) return false;
  if (/^(which|what) years?\b|^when (did|was|were|has|have)\b|\byears? when\b/.test(t)) return true;
  return /\d/.test(t) || /\b(above|below|over|under|more than|less than|at least|within|near|top|by country|total|how many|not in|with|countries|cities|power|ports?|airports?|hospitals?|elections?|wars?|coups?|recessions?|leaders)\b/.test(t);
}

export const isCond = (c: AnyCond): c is Cond => !("any" in c);

// The list's map layer, or for events a layer-like description (its kinds and own columns), so the
// chips treat both the same way.
export function listLayer(o: Options | null, list: string): LayerOption | undefined {
  if (!o) return undefined;
  if (list === "events") {
    return { id: "events", one: "event", many: "events", count: 0, domain: "history", kind: "events", note: "", as_of: null,
      size: null, category: "Kind of event", categories: o.events.kinds.map((k) => k.label), fields: o.events.fields };
  }
  return o.layers.find((l) => `layer:${l.id}` === list);
}
