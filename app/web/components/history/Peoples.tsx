"use client";

import * as maplibregl from "maplibre-gl";
import { useEffect, useMemo, useRef } from "react";
import { yl } from "@/lib/long";
import { escHtml, onOwnClick, useOwnLayers, type OwnLayer } from "@/lib/mapOwn";
import { peopleShape, usePeoples, type PastPeople } from "@/lib/oldMaps";

// Peoples and cultures on a history map, where no state's borders are recorded: soft-edged areas with
// italic names, under the states; fainter and over them where newcomers' states came later. The areas
// are approximate (volunteers' maps), so there is never a border line. A click opens a card.
const KIND: Record<PastPeople["kind"], string> = {
  people: "A named people",
  culture: "A culture known from what archaeologists dig up: the name is theirs, not the people's own",
  broad: "A broad group of many peoples, drawn as one area",
};
const colour = (name: string) => {
  let h = 0;
  for (const c of name) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return `hsl(${h % 360} 34% 58%)`;
};
// The soft edge: a wide blurred line in the area's own colour, as wide as suits the area's size.
const wide = (k: number): maplibregl.ExpressionSpecification => ["interpolate", ["exponential", 2], ["zoom"], 0, ["*", ["get", "soft"], k], 7, ["*", ["get", "soft"], k * 128]] as unknown as maplibregl.ExpressionSpecification;
const layer = (id: string, faint: boolean, spec: object): OwnLayer => ({ spec: { id, source: "oldpeople", filter: ["==", ["get", "faint"], faint], ...spec } as unknown as maplibregl.LayerSpecification,
  under: faint ? undefined : ["ov-areas", "line"] });
const edge = { type: "line", layout: { "line-join": "round" }, paint: { "line-color": ["get", "color"], "line-width": wide(1), "line-blur": wide(1) } };
const LAYERS: OwnLayer[] = [
  layer("ov-oldpeople", false, { type: "fill", paint: { "fill-color": ["get", "color"], "fill-antialias": false, "fill-opacity": ["case", ["==", ["get", "kind"], "broad"], 0.24, 0.42] } }),
  layer("ov-oldpeople-edge", false, { ...edge, paint: { ...edge.paint, "line-opacity": ["case", ["==", ["get", "kind"], "broad"], 0.16, ["<", ["get", "size"], 60], 0.1, 0.28] } }),
  layer("ov-oldpeople-faint", true, { type: "fill", paint: { "fill-color": ["get", "color"], "fill-antialias": false, "fill-opacity": 0.16 } }),
  layer("ov-oldpeople-faint-edge", true, { ...edge, paint: { ...edge.paint, "line-opacity": 0.12 } }),
  { spec: { id: "ov-oldpeople-names", type: "symbol", source: "oldpeople-names",
    layout: { "text-field": ["get", "name"], "text-font": ["Noto Sans Italic"], "text-max-width": 7, "text-padding": 5, "symbol-sort-key": ["-", 0, ["get", "size"]],
      "text-size": ["interpolate", ["linear"], ["zoom"], 1, 10, 5, 12.5, 8, 14] },
    paint: { "text-color": "#4a3b2a", "text-opacity": ["case", ["get", "faint"], 0.72, 0.95], "text-halo-color": "rgba(255,255,255,0.85)", "text-halo-width": 1.3 } } as unknown as maplibregl.LayerSpecification },
];

export default function Peoples({ map, on, year }: { map: maplibregl.Map | null; on: boolean; year: number }) {
  const got = usePeoples(on, year);
  const popup = useRef<maplibregl.Popup | null>(null);
  const data = useMemo(() => {
    const props = (p: PastPeople) => ({ key: p.key, name: p.name, kind: p.kind, faint: p.faint, size: p.size, color: colour(p.name),
      // Small areas packed side by side (Australia) get hardly any: their edges would add up to what looks like borders.
      soft: p.size < 60 ? 0.12 : Math.max(0.35, Math.min(4, Math.sqrt(p.size) * 0.16)),
      label: `<i>${escHtml(p.name)}</i><br/><span style="opacity:.7">${p.kind === "broad" ? "Many peoples, one area" : p.kind === "culture" ? "Culture" : "People"}, about ${escHtml(yl(p.map))} (approximate)</span>` });
    const fc = (features: GeoJSON.Feature[]): GeoJSON.FeatureCollection => ({ type: "FeatureCollection", features });
    return !got ? { oldpeople: null, "oldpeople-names": null } : {
      oldpeople: fc(got.map((p) => ({ type: "Feature", geometry: peopleShape(p.key), properties: props(p) }))),
      "oldpeople-names": fc(got.map((p) => ({ type: "Feature", geometry: { type: "Point", coordinates: p.at }, properties: props(p) }))),
    };
  }, [got]);
  useOwnLayers(map, on, data, LAYERS);
  const list = useRef(got);
  list.current = got;
  useEffect(() => {
    if (!map || !on) return;
    onOwnClick(map, "peoples", { layers: ["ov-oldpeople-names", "ov-oldpeople-faint", "ov-oldpeople"], order: 5, go: (f, at) => {
      const p = list.current?.find((x) => x.key === f.properties?.key);
      if (!p) return;
      popup.current?.remove();
      const search = `https://en.wikipedia.org/w/index.php?search=${encodeURIComponent(p.name)}`;
      popup.current = new maplibregl.Popup({ closeButton: true, maxWidth: "300px", offset: 6 }).setLngLat(at).setHTML(
        `<b>${escHtml(p.name)}</b><br/>${KIND[p.kind]}.<br/><span class="muted">From a map of about ${escHtml(yl(p.map))}, drawn by volunteers: the edges are approximate`
        + `${p.faint ? ", and by now states from elsewhere claimed this land" : ""}.${p.raw && p.raw !== p.name ? ` The source calls it “${escHtml(p.raw)}”.` : ""}</span>`
        + `<br/><a href="${search}" target="_blank" rel="noopener">Look up on Wikipedia</a> · <a href="https://github.com/aourednik/historical-basemaps" target="_blank" rel="noopener">Source: historical-basemaps</a>`).addTo(map);
    } });
    return () => { onOwnClick(map, "peoples", null); popup.current?.remove(); };
  }, [map, on]);
  return null;
}
