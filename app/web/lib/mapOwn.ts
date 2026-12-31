// For components that draw their own sources and layers on a WorldMap (peoples, trade routes, wars):
// put them in place, put them back when the map's style changes, keep their data fresh, take them
// away again, and share its clicks.

import * as maplibregl from "maplibre-gl";
import { useEffect, useRef } from "react";

export type OwnLayer = { spec: maplibregl.LayerSpecification; under?: string[]; top?: boolean; sea?: boolean }; // under: below the first of these that is there, else below "hover"; top: over everything, the base map's names too; sea: under the base map's water, which cuts it to the coast
const EMPTY: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [] };

// data: each source's features (null draws nothing yet). layers and images are read when the map is (re)made, so
// they must not change while on.
export function useOwnLayers(map: maplibregl.Map | null, on: boolean, data: Record<string, GeoJSON.FeatureCollection | null>,
  layers: OwnLayer[], images?: () => Record<string, ImageData>) {
  const now = useRef(data);
  now.current = data;
  const sources = Object.keys(data).join(",");
  useEffect(() => {
    if (!map || !on) return;
    const m = map;
    const ids = sources.split(",");
    const add = () => {
      if (!m.getStyle() || !m.getLayer("hover")) return; // the map's own layers first ("hover" is the last of them)
      if (images) for (const [id, img] of Object.entries(images())) if (!m.hasImage(id)) m.addImage(id, img, { pixelRatio: 2 });
      for (const id of ids) if (!m.getSource(id)) m.addSource(id, { type: "geojson", data: now.current[id] ?? EMPTY });
      for (const l of layers) if (!m.getLayer(l.spec.id)) m.addLayer(l.spec, l.top ? undefined : l.sea ? m.getStyle().layers.find((x) => "source-layer" in x && x["source-layer"] === "water")?.id ?? "hover" : [...(l.under ?? []), "hover"].find((x) => m.getLayer(x)));
    };
    if (m.isStyleLoaded()) add(); else m.once("load", add);
    m.on("styledata", add);
    return () => {
      m.off("load", add);
      m.off("styledata", add);
      try {
        for (const l of layers) if (m.getLayer(l.spec.id)) m.removeLayer(l.spec.id);
        for (const id of ids) if (m.getSource(id)) m.removeSource(id);
      } catch { /* the map was closed */ }
    };
  }, [map, on, sources]); // eslint-disable-line react-hooks/exhaustive-deps
  const last = useRef<Record<string, GeoJSON.FeatureCollection | null>>({});
  useEffect(() => {
    if (!map || !on || !map.getStyle()) { last.current = {}; return; }
    for (const [id, fc] of Object.entries(data)) {
      if (last.current[id] === fc) continue;
      last.current[id] = fc;
      (map.getSource(id) as maplibregl.GeoJSONSource | undefined)?.setData(fc ?? EMPTY);
    }
  });
}

// Clicks: each component says which of its layers can be clicked and what a click does. WorldMap's click
// handler asks here before it opens the state or country underneath.
type Clicker = { layers: string[]; go: (f: maplibregl.MapGeoJSONFeature, at: maplibregl.LngLat) => void; order: number };
const clickers = new WeakMap<maplibregl.Map, Map<string, Clicker>>();
const taken = new WeakSet<Event>();

export function onOwnClick(m: maplibregl.Map, id: string, c: Clicker | null) {
  if (!clickers.has(m)) clickers.set(m, new Map());
  if (c) clickers.get(m)!.set(id, c);
  else clickers.get(m)!.delete(id);
}

export function ownClickAt(m: maplibregl.Map, e: maplibregl.MapMouseEvent): boolean {
  for (const c of [...(clickers.get(m)?.values() ?? [])].sort((a, b) => a.order - b.order)) {
    const layers = c.layers.filter((l) => m.getLayer(l));
    if (!layers.length) continue;
    const f = m.queryRenderedFeatures([[e.point.x - 4, e.point.y - 4], [e.point.x + 4, e.point.y + 4]], { layers })[0];
    if (!f) continue;
    taken.add(e.originalEvent);
    c.go(f, e.lngLat);
    return true;
  }
  return false;
}
// A click used up by a card already opened: the country under it stays shut.
export const takeClick = (e: maplibregl.MapMouseEvent) => { taken.add(e.originalEvent); };
export const ownClickTook = (e: maplibregl.MapMouseEvent) => taken.has(e.originalEvent);

export const escHtml = (s: unknown) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]!));

// A smooth line through stops, as short straight pieces.
export type LonLat = [number, number];
export function smooth(p: LonLat[]): LonLat[] {
  if (p.length < 3) return p;
  const out: LonLat[] = [];
  for (let i = 0; i < p.length - 1; i++) {
    const a = p[i - 1] ?? p[i], b = p[i], c = p[i + 1], d = p[i + 2] ?? c;
    for (let k = 0; k < 10; k++) {
      const t = k / 10;
      const f = (j: 0 | 1) => 0.5 * (2 * b[j] + (c[j] - a[j]) * t + (2 * a[j] - 5 * b[j] + 4 * c[j] - d[j]) * t * t + (3 * b[j] - a[j] - 3 * c[j] + d[j]) * t ** 3);
      out.push([f(0), f(1)]);
    }
  }
  out.push(p[p.length - 1]);
  return out;
}

// Longitudes made continuous, so a line over the 180th meridian doesn't run back round the world.
export function unwrapLine(p: LonLat[]): LonLat[] {
  let last = p[0]?.[0] ?? 0;
  return p.map(([x, y]) => {
    let v = x;
    while (v - last > 180) v -= 360;
    while (v - last < -180) v += 360;
    last = v;
    return [v, y];
  });
}
