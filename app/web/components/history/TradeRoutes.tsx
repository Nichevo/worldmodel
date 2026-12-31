"use client";

import * as maplibregl from "maplibre-gl";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, get, type LongVoyage } from "@/lib/api";
import { useViewBox } from "@/lib/historyMode";
import { yl } from "@/lib/long";
import { setMapYear } from "@/lib/longYear";
import { LABEL_FONT } from "@/lib/mapfont";
import { escHtml, onOwnClick, smooth, unwrapLine, useOwnLayers, type OwnLayer } from "@/lib/mapOwn";
import { useTradeRoutes, type TradeRoute } from "@/lib/oldMaps";

// Old trade routes: those in use in the Then year (all of them on today's map), the Roman roads as they
// really ran once loaded, and the great voyages as dotted lines near their years. A click opens the
// route's card; a small list shows when each was in use.
const COLOUR = { land: "#9a4b12", river: "#5b3fa8", sea: "#0b6f78", voyage: "#8a1c5a" } as const;
const WORD = { land: "Overland", river: "By river", sea: "By sea" } as const;
const width = (k: number): maplibregl.ExpressionSpecification => ["interpolate", ["linear"], ["zoom"], 1, 1.6 + k, 5, 3 + k, 9, 4 + k];
const line = (id: string, how: string, extra: object): OwnLayer => ({ spec: { id, type: "line", source: "oldroutes", filter: ["==", ["get", "how"], how],
  layout: { "line-join": "round", "line-cap": how === "voyage" ? "round" : "butt" }, paint: { "line-color": ["get", "color"], "line-width": width(0), ...extra } } as maplibregl.LayerSpecification });
const LAYERS: OwnLayer[] = [
  { spec: { id: "ov-oldroads", type: "line", source: "oldroads", layout: { "line-join": "round", "line-cap": "round" },
    paint: { "line-color": COLOUR.land, "line-opacity": ["case", ["==", ["get", "sure"], "hypothetical"], 0.45, 0.85],
      "line-width": ["interpolate", ["linear"], ["zoom"], 2, ["case", ["==", ["get", "main"], true], 0.8, 0.4], 8, ["case", ["==", ["get", "main"], true], 2.6, 1.2]] } } as unknown as maplibregl.LayerSpecification },
  { spec: { id: "ov-oldroutes-case", type: "line", source: "oldroutes", filter: ["!=", ["get", "how"], "voyage"], layout: { "line-join": "round", "line-cap": "round" },
    paint: { "line-color": "#ffffff", "line-opacity": 0.75, "line-width": width(2.4) } } },
  line("ov-oldroutes-land", "land", {}),
  line("ov-oldroutes-sea", "sea", { "line-dasharray": [2.4, 1.3] }),
  line("ov-oldroutes-voyage", "voyage", { "line-dasharray": [0.1, 2.1] }),
  { spec: { id: "ov-oldstops", type: "circle", source: "oldstops", minzoom: 2.2, paint: { "circle-color": "#ffffff", "circle-stroke-color": ["get", "color"], "circle-stroke-width": 1.6,
    "circle-radius": ["interpolate", ["linear"], ["zoom"], 2, 2.4, 6, 4] } } },
  { spec: { id: "ov-oldroutes-names", type: "symbol", source: "oldroutes", filter: ["==", ["get", "main"], true],
    layout: { "symbol-placement": "line", "text-field": ["get", "name"], "text-font": LABEL_FONT, "text-size": 12, "text-offset": [0, -0.9], "symbol-spacing": 420, "text-max-angle": 40 },
    paint: { "text-color": ["get", "color"], "text-halo-color": "#ffffff", "text-halo-width": 1.8 } } as unknown as maplibregl.LayerSpecification },
  { spec: { id: "ov-oldstops-names", type: "symbol", source: "oldstops", minzoom: 3.4,
    layout: { "text-field": ["get", "name"], "text-font": LABEL_FONT, "text-size": 11, "text-variable-anchor": ["left", "right", "top", "bottom"], "text-radial-offset": 0.6, "text-justify": "auto" },
    paint: { "text-color": "#33302a", "text-halo-color": "#ffffff", "text-halo-width": 1.4 } } as unknown as maplibregl.LayerSpecification },
];

let voyageAsk: Promise<LongVoyage[]> | null = null;
const fc = (features: GeoJSON.Feature[]): GeoJSON.FeatureCollection => ({ type: "FeatureCollection", features });
const START = -1600, END = 1900;

// year: the Then year, or null on today's map (every route, with its dates).
export default function TradeRoutes({ map, on, year, voyages }: { map: maplibregl.Map | null; on: boolean; year: number | null; voyages: boolean }) {
  const got = useTradeRoutes(on);
  const [sails, setSails] = useState<LongVoyage[]>([]);
  useEffect(() => {
    if (!on || !voyages) return;
    let live = true;
    voyageAsk ??= api.longVoyages();
    voyageAsk.then((v) => live && setSails(v)).catch(() => { voyageAsk = null; });
    return () => { live = false; };
  }, [on, voyages]);
  const used = useMemo(() => (got?.routes ?? []).filter((r) => year === null || (year >= r.from && year <= r.to)), [got, year]);
  const sailing = useMemo(() => (voyages ? sails.filter((v) => year === null || (year >= v.stops[0].year - 10 && year <= v.stops[v.stops.length - 1].year + 10)) : []), [sails, voyages, year]);

  // The real Roman roads for the area in view: main roads far out, every road close in.
  const roman = on && !!got?.loaded.roman_roads && used.some((r) => r.layer === "roman_roads");
  const box = useViewBox(map, roman);
  const [roads, setRoads] = useState<GeoJSON.FeatureCollection | null>(null);
  useEffect(() => {
    if (!roman || !box || !map) { setRoads(null); return; }
    let live = true;
    const t = setTimeout(() => {
      get<GeoJSON.FeatureCollection>("/geo/roman_roads", { west: box[0], south: box[1], east: Math.min(180, box[2]), north: box[3], zoom: +map.getZoom().toFixed(1) })
        .then((d) => live && setRoads(fc((d.features ?? []).map((f) => ({ ...f, properties: { ...f.properties, route: "roman_roads",
          label: `<b>Roman road</b>${f.properties?.name ? `<br/>${escHtml(f.properties.name)}` : ""}<br/><span style="opacity:.7">${f.properties?.main ? "Main road" : "Smaller road"}${f.properties?.sure ? `, course ${escHtml(f.properties.sure)}` : ""}${Number.isFinite(f.properties?.from) ? `; from ${escHtml(yl(Number(f.properties?.from)))}` : ""}${f.properties?.built ? `; ${escHtml(f.properties.built)}` : ""}</span>` } }))))).catch(() => {});
    }, 250);
    return () => { live = false; clearTimeout(t); };
  }, [roman, map, box?.join(",")]); // eslint-disable-line react-hooks/exhaustive-deps

  const data = useMemo(() => {
    const lines: GeoJSON.Feature[] = [], stops: GeoJSON.Feature[] = [];
    for (const r of used) {
      const color = COLOUR[r.kind];
      const longest = r.paths.reduce((best, p, i) => (p.length > r.paths[best].length ? i : best), 0);
      if (!(r.layer === "roman_roads" && roads?.features.length)) r.paths.forEach((p, i) => lines.push({ type: "Feature", geometry: { type: "LineString", coordinates: smooth(p) }, properties: {
        route: r.id, name: r.name, how: r.kind === "sea" ? "sea" : "land", color, main: i === longest,
        label: `<b>${escHtml(r.name)}</b><br/>${escHtml(yl(r.from))} to ${escHtml(yl(r.to))}<br/>${escHtml(r.goods)}` } }));
      for (const [name, lon, lat] of r.stops) stops.push({ type: "Feature", geometry: { type: "Point", coordinates: [lon, lat] }, properties: { name, color, route: r.id } });
    }
    for (const v of sailing) {
      const a = v.stops[0].year, b = v.stops[v.stops.length - 1].year;
      lines.push({ type: "Feature", geometry: { type: "LineString", coordinates: smooth(unwrapLine(v.stops.map((s) => [s.lon, s.lat]))) }, properties: {
        voyage: v.id, name: v.name, how: "voyage", color: COLOUR.voyage, main: true, label: `<b>${escHtml(v.name)}</b><br/>${escHtml(v.who)}, ${a === b ? yl(a) : `${yl(a)} to ${yl(b)}`}` } });
    }
    return { oldroads: roman ? roads : null, oldroutes: fc(lines), oldstops: fc(stops) };
  }, [used, sailing, roads, roman]);
  useOwnLayers(map, on, data, LAYERS);

  const popup = useRef<maplibregl.Popup | null>(null);
  const routes = useRef({ got, sails });
  routes.current = { got, sails };
  const card = (html: string, at: maplibregl.LngLatLike) => {
    popup.current?.remove();
    popup.current = new maplibregl.Popup({ closeButton: true, maxWidth: "320px", offset: 6 }).setLngLat(at).setHTML(html).addTo(map!);
  };
  const routeHtml = (r: TradeRoute, road = "") => `<b>${escHtml(r.name)}</b><br/>${WORD[r.kind]}, ${escHtml(yl(r.from))} to ${escHtml(yl(r.to))}${road}`
    + `<br/><b>Carried:</b> ${escHtml(r.goods)}<br/>${escHtml(r.text)}<br/>${r.links.map((l) => `<a href="${escHtml(l.url)}" target="_blank" rel="noopener">${escHtml(l.label)}</a>`).join(" · ")}`
    + `<br/><span class="muted">${road ? "Roads from Itiner-e (CC BY 4.0)." : "A simplified line: the way taken varied."}</span>`;
  const htmlOf = useRef(routeHtml);
  htmlOf.current = routeHtml;
  const cardOf = useRef(card);
  cardOf.current = card;
  useEffect(() => {
    if (!map || !on) return;
    onOwnClick(map, "routes", { layers: ["ov-oldroutes-land", "ov-oldroutes-sea", "ov-oldroutes-voyage", "ov-oldstops", "ov-oldroads"], order: 1, go: (f, at) => {
      const p = f.properties as Record<string, unknown>;
      const v = p.voyage ? routes.current.sails.find((x) => x.id === p.voyage) : null;
      if (v) {
        cardOf.current(`<b>${escHtml(v.name)}</b><br/>${escHtml(v.who)}<br/>${v.stops.map((s) => `${escHtml(yl(s.year))}: ${escHtml(s.place)}`).join("<br/>")}`
          + `<br/><a href="https://en.wikipedia.org/wiki/${encodeURIComponent(v.wikipedia)}" target="_blank" rel="noopener">Wikipedia</a>`, at);
        return;
      }
      const r = routes.current.got?.routes.find((x) => x.id === p.route);
      if (r) cardOf.current(htmlOf.current(r, f.layer.id === "ov-oldroads" ? `<br/>${String(p.label ?? "").split("<br/>").slice(1).join("<br/>")}` : ""), at);
    } });
    return () => { onOwnClick(map, "routes", null); popup.current?.remove(); };
  }, [map, on]);

  const [open, setOpen] = useState(false); // folded at first: it would cover the map's key
  if (!on || !got) return null;
  const x = (y: number) => ((Math.max(START, Math.min(END, y)) - START) / (END - START)) * 100;
  const goTo = (r: TradeRoute) => {
    if (!map) return;
    if (year !== null && (year < r.from || year > r.to)) setMapYear(Math.round((r.from + r.to) / 2));
    const pts = r.paths.flat();
    map.fitBounds([[Math.min(...pts.map((p) => p[0])), Math.min(...pts.map((p) => p[1]))], [Math.max(...pts.map((p) => p[0])), Math.max(...pts.map((p) => p[1]))]], { duration: 900,
      padding: { top: 60, bottom: 60, right: 60, left: map.getContainer().clientWidth > 900 ? 330 : 40 } });
    const mid = r.paths[0][Math.floor(r.paths[0].length / 2)];
    card(routeHtml(r), mid);
  };
  if (!open) return <button className="old-routes-tab small" onClick={() => setOpen(true)} title="When each old trade route was in use">Trade routes: {used.length} in use</button>;
  return (
    <aside className="old-routes" aria-label="Old trade routes">
      <div className="old-routes-head"><b>Trade routes</b> <span className="small muted">{year === null ? "all, with their dates" : `${used.length} in use in ${yl(year)}`}</span>
        <button className="small" onClick={() => setOpen(false)}>Fold</button></div>
      <div className="old-routes-list">
        {got.routes.map((r) => (
          <button key={r.id} className={used.includes(r) ? "on" : ""} onClick={() => goTo(r)} title={`${yl(r.from)} to ${yl(r.to)}: ${r.goods}`}>
            <span>{r.name}</span>
            <i><em style={{ left: `${x(r.from)}%`, width: `${Math.max(1, x(r.to) - x(r.from))}%`, background: COLOUR[r.kind] }} />{year !== null && <u style={{ left: `${x(year)}%` }} />}</i>
          </button>
        ))}
      </div>
      <p className="small muted">{yl(START)} to {yl(END)}. Solid: land or river. Dashed: sea.{voyages ? ` Dotted: voyages${year === null ? "" : ` within 10 years (${sailing.length})`}.` : ""}</p>
    </aside>
  );
}
