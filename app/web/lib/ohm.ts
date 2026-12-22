// OpenHistoricalMap's border lines on the history maps: dates, the map layers that draw them
// straight from OpenHistoricalMap's vector tiles (nothing is stored here), the click card, and
// the coverage numbers for the year bar (from the API's ohm_states table).

import type * as maplibregl from "maplibre-gl";
import { useEffect, useState } from "react";
import { get } from "@/lib/api";
import { LABEL_FONT } from "@/lib/mapfont";

export const OHM_LETTER = "Ć";
export const OHM_SOURCE = "ohm";
export const OHM_TILES = "https://vtiles.openhistoricalmap.org/maps/osm/{z}/{x}/{y}.pbf";
export const OHM_ATTRIBUTION = '<a href="https://www.openhistoricalmap.org/copyright" target="_blank" rel="noopener">OpenHistoricalMap</a> (CC0)';
export const OHM_LAYERS = ["ohm-inner", "ohm-lines", "ohm-names"] as const;
export const OHM_LINE = "#1d1d1d";
export const OHM_STATE = "ohmdate"; // the MapLibre global state the layers' filters read

// The app's year (negative for BC, no year 0) as OpenHistoricalMap's decimal year at 1 July
// (astronomical years: 0 is 1 BC, -499 is 500 BC). A month (YYYY-MM) gives its 15th.
export function ohmDate(year: number, month?: string | null): number {
  if (month && /^\d{4}-\d{2}$/.test(month)) return +month.slice(0, 4) + (+month.slice(5, 7) - 1) / 12 + 14.5 / 365;
  return (year < 0 ? year + 1 : year) + 0.5;
}

// A feature alive on the date in the global state: begun by it and not yet ended. A feature with no
// start date is left out (OpenHistoricalMap's undated lines are mostly unfinished work).
const alive: maplibregl.FilterSpecification = ["all",
  ["has", "start_decdate"],
  ["<=", ["to-number", ["get", "start_decdate"]], ["global-state", OHM_STATE]],
  [">", ["coalesce", ["to-number", ["get", "end_decdate"]], 1e9], ["global-state", OHM_STATE]]] as unknown as maplibregl.FilterSpecification;

export type OhmInner = "zoom" | "always" | "off";

// The layers: country and empire lines (admin levels 1 and 2), provinces and states inside them
// (3 to 6, thin grey, from zoom 4 unless always), and the countries' names.
export function ohmLayers(inner: OhmInner, dark: boolean): maplibregl.LayerSpecification[] {
  const ink = dark ? "#f1f1f1" : OHM_LINE;
  const halo = dark ? "#111111" : "#ffffff";
  const out: maplibregl.LayerSpecification[] = [];
  if (inner !== "off") {
    out.push({ id: "ohm-inner", type: "line", source: OHM_SOURCE, "source-layer": "land_ohm_lines", minzoom: inner === "always" ? 0 : 4,
      filter: ["all", alive, [">=", ["to-number", ["get", "admin_level"]], 3], ["<=", ["to-number", ["get", "admin_level"]], 6]] as unknown as maplibregl.FilterSpecification,
      layout: { "line-join": "round" },
      paint: { "line-color": dark ? "#bdbdbd" : "#6b6b6b", "line-opacity": 0.7,
        "line-width": ["interpolate", ["linear"], ["zoom"], 3, 0.3, 8, 0.9] } } as maplibregl.LayerSpecification);
  }
  out.push({ id: "ohm-lines", type: "line", source: OHM_SOURCE, "source-layer": "land_ohm_lines",
    filter: ["all", alive, ["<=", ["to-number", ["get", "admin_level"]], 2]] as unknown as maplibregl.FilterSpecification,
    layout: { "line-join": "round", "line-cap": "round" },
    paint: { "line-color": ink, "line-opacity": 0.9, "line-width": ["interpolate", ["linear"], ["zoom"], 1, 0.7, 4, 1.2, 8, 2] } } as maplibregl.LayerSpecification);
  out.push({ id: "ohm-names", type: "symbol", source: OHM_SOURCE, "source-layer": "land_ohm_centroids",
    filter: ["all", alive, ["==", ["to-number", ["get", "admin_level"]], 2]] as unknown as maplibregl.FilterSpecification,
    layout: { "text-field": ["coalesce", ["get", "name_en"], ["get", "name"]], "text-font": LABEL_FONT,
      "text-size": ["interpolate", ["linear"], ["zoom"], 1, 9, 5, 12, 8, 14], "text-max-width": 8,
      "symbol-sort-key": ["-", 0, ["coalesce", ["to-number", ["get", "area"]], 0]], "text-padding": 4 },
    paint: { "text-color": ink, "text-halo-color": halo, "text-halo-width": 1.4 } } as maplibregl.LayerSpecification);
  return out;
}

// How OpenHistoricalMap writes a date ("1841-05-03", "1652-02", "1195", "-0043") in words.
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export function ohmDateWords(d: unknown): string {
  const m = /^(-?)(\d{1,4})(?:-(\d{2}))?(?:-(\d{2}))?/.exec(String(d ?? ""));
  if (!m) return String(d ?? "");
  const y = +m[2];
  const year = m[1] ? `${y + 1} BC` : String(y); // astronomical: -0043 is 44 BC
  if (!m[3]) return year;
  if (!m[4]) return `${MONTHS[+m[3] - 1] ?? m[3]} ${year}`;
  return `${+m[4]} ${MONTHS[+m[3] - 1] ?? m[3]} ${year}`;
}

export const ohmSpan = (start: unknown, end: unknown) =>
  `${start ? ohmDateWords(start) : "?"} to ${end ? ohmDateWords(end) : "now"}`;

// One state's details from the ohm_states table, for the click card.
export type OhmState = {
  osm_id: number; name: string; name_en: string; admin_level: number; border_type: string | null;
  start_date: string; end_date: string | null; from_dec: number; to_dec: number | null; wikidata: string | null;
  wikipedia: string | null; start_event: string | null; end_event: string | null; end_note: string | null;
  versions: number; before: { osm_id: number; start_date: string; end_date: string | null } | null;
  after: { osm_id: number; start_date: string; end_date: string | null } | null;
  cliopatria: { polity_key: string; name: string; from_year: number; to_year: number } | null;
};

const esc = (s: unknown) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]!));

// "en:Treaty of Waitangi" -> its Wikipedia address.
export function wikipediaUrl(w: string | null | undefined): string | null {
  const m = /^([a-z-]{2,12}):(.+)$/.exec(w ?? "");
  return m ? `https://${m[1]}.wikipedia.org/wiki/${encodeURIComponent(m[2].replace(/ /g, "_"))}` : null;
}

// The card for a clicked name or line: what the tile says at once, then the table's details.
export function ohmCardHtml(p: Record<string, unknown>, s: OhmState | null, layer: string): string {
  const rel = Number(p.osm_id);
  const isName = layer === "ohm-names";
  const name = isName ? String(p.name_en ?? p.name ?? "A state") : "A border line";
  const own = isName && p.name && p.name !== p.name_en ? `<br/><span class="muted">${esc(p.name)}</span>` : "";
  const kind = (s?.border_type ?? p.border_type) ? ` · ${esc(s?.border_type ?? p.border_type)}` : "";
  const lines = [`<b>${esc(name)}</b>${own}`, `${esc(ohmSpan(s?.start_date ?? p.start_date, s?.end_date ?? p.end_date))}${kind}`];
  if (!isName) lines.push(`<span class="muted">Level ${esc(p.admin_level)} border (${Number(p.admin_level) <= 2 ? "between countries" : "inside a country"})</span>`);
  if (s?.start_event) lines.push(`Began: ${esc(s.start_event)}`);
  if (s?.end_event || s?.end_note) lines.push(`Ended: ${esc([s.end_event, s.end_note].filter(Boolean).join("; "))}`);
  if (s && s.versions > 1) lines.push(`<span class="muted">${s.versions} versions of its borders in OpenHistoricalMap${s.before ? `; before this ${esc(ohmSpan(s.before.start_date, s.before.end_date))}` : ""}${s.after ? `; next from ${esc(ohmDateWords(s.after.start_date))}` : ""}</span>`);
  if (s?.cliopatria) lines.push(`<span class="muted">Cliopatria's shape for it: ${esc(s.cliopatria.name)}, ${s.cliopatria.from_year} to ${s.cliopatria.to_year}</span>`);
  const links = [
    Number.isFinite(rel) ? `<a href="https://www.openhistoricalmap.org/${isName ? "relation" : "way"}/${Math.abs(rel)}" target="_blank" rel="noopener">OpenHistoricalMap</a>` : "",
    s?.wikipedia && wikipediaUrl(s.wikipedia) ? `<a href="${esc(wikipediaUrl(s.wikipedia))}" target="_blank" rel="noopener">Wikipedia</a>` : "",
    s?.wikidata ? `<a href="https://www.wikidata.org/wiki/${esc(s.wikidata)}" target="_blank" rel="noopener">Wikidata</a>` : "",
  ].filter(Boolean);
  if (links.length) lines.push(links.join(" · "));
  return lines.join("<br/>");
}

export const ohmState = (relation: number) => get<OhmState>(`/long/ohm/state/${relation}`);

// Clicks on a map's OpenHistoricalMap names, handled by the component that drew them; WorldMap's own
// click handler asks here first so a click on a name doesn't also open the state under it.
const clickers = new WeakMap<maplibregl.Map, (f: maplibregl.MapGeoJSONFeature, at: maplibregl.LngLat) => void>();
export function onOhmClick(m: maplibregl.Map, f: ((f: maplibregl.MapGeoJSONFeature, at: maplibregl.LngLat) => void) | null) {
  if (f) clickers.set(m, f);
  else clickers.delete(m);
}
export function ohmClickAt(m: maplibregl.Map, point: maplibregl.Point, at: maplibregl.LngLat): boolean {
  const go = clickers.get(m);
  const layers = ["ohm-names", "ohm-lines"].filter((l) => m.getLayer(l));
  if (!go || !layers.length) return false;
  const box: [maplibregl.PointLike, maplibregl.PointLike] = [[point.x - 4, point.y - 4], [point.x + 4, point.y + 4]];
  const f = m.queryRenderedFeatures(box, { layers: ["ohm-names"].filter((l) => m.getLayer(l)) })[0]
    ?? (m.getZoom() >= 3 ? m.queryRenderedFeatures([[point.x - 2, point.y - 2], [point.x + 2, point.y + 2]], { layers: ["ohm-lines"] })[0] : undefined);
  if (!f) return false;
  go(f, at);
  return true;
}

// Countries alive every `step` years in each border source, for the year bar.
export type OhmCoverage = { step: number; years: number[]; ohm: number[]; clio: number[]; loaded: { ohm: boolean; clio: boolean } };
let coverageAsk: Promise<OhmCoverage> | null = null;
export function useOhmCoverage(on: boolean): OhmCoverage | null {
  const [got, setGot] = useState<OhmCoverage | null>(null);
  useEffect(() => {
    if (!on) return;
    let live = true;
    coverageAsk ??= get<OhmCoverage>("/long/ohm/coverage", { step: 10 });
    coverageAsk.then((c) => live && setGot(c)).catch(() => { coverageAsk = null; });
    return () => { live = false; };
  }, [on]);
  return on ? got : null;
}

// The states OpenHistoricalMap draws in a map's view now (from its rendered names), biggest first.
export type OhmInView = { id: number; name: string; start: string; end: string | null; kind: string | null };
export function ohmInView(m: maplibregl.Map | null, most = 12): OhmInView[] {
  if (!m || !m.getLayer("ohm-names")) return [];
  const seen = new Map<string, OhmInView & { area: number }>();
  for (const f of m.queryRenderedFeatures({ layers: ["ohm-names"] })) {
    const p = f.properties as Record<string, unknown>;
    const name = String(p.name_en ?? p.name ?? "");
    const area = Number(p.area) || 0;
    if (!name || (seen.get(name)?.area ?? -1) >= area) continue;
    seen.set(name, { id: Math.abs(Number(p.osm_id)), name, start: String(p.start_date ?? ""), end: p.end_date ? String(p.end_date) : null,
      kind: p.border_type ? String(p.border_type) : null, area });
  }
  return [...seen.values()].sort((a, b) => b.area - a.area).slice(0, most).map(({ area: _a, ...r }) => r); // eslint-disable-line @typescript-eslint/no-unused-vars
}
