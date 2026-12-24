"use client";

// The Flows page's map: arcs from (or to) one country, wider for bigger flows, with the country's partners as
// dots; hover an arc or dot for its figure, click one to make that country the middle.

import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource } from "maplibre-gl";
import { useEffect, useRef } from "react";
import { addDetail, ONLINE_FONTS, quietMapErrors } from "@/lib/basemap";
import { cssVar } from "@/lib/colors";
import { countryShapes } from "@/lib/geo";
import { arc, big, type Flows } from "@/lib/mapextra";
import { useSettings } from "@/lib/settings";
import { startMap } from "@/lib/startmap";

export default function FlowMap({ data, onPick, height = 520 }: { data: Flows | null; onPick?: (id: string) => void; height?: number }) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const ready = useRef(false);
  const settings = useSettings();
  const pickRef = useRef(onPick);
  pickRef.current = onPick;
  const paint = useRef<() => void>(() => {});

  paint.current = () => {
    const m = map.current;
    if (!m || !ready.current) return;
    const items = (data?.items ?? []).filter((i) => i.at);
    const max = Math.max(1, ...items.map((i) => i.value));
    const at = data?.at;
    const lines: GeoJSON.Feature[] = at ? items.map((i, k) => {
      const [a, b] = data!.direction === "in" ? [i.at!, at] : [at, i.at!];
      return { type: "Feature", properties: { id: i.entity_id, name: i.name, w: 1 + 11 * Math.sqrt(i.value / max), rank: k,
        text: `${i.name}: ${big(i.value, data!.unit)}${i.share != null ? ` (${(i.share * 100).toFixed(1)}%)` : ""}` },
        geometry: { type: "LineString", coordinates: arc(a, b) } };
    }) : [];
    const dots: GeoJSON.Feature[] = items.map((i) => ({ type: "Feature", properties: { id: i.entity_id, name: i.name,
      label: `${i.name} ${big(i.value)}`, r: 3 + 6 * Math.sqrt(i.value / max) }, geometry: { type: "Point", coordinates: i.at! } }));
    if (at) dots.push({ type: "Feature", properties: { id: data!.entity, name: data!.name, label: data!.name, r: 8, home: true }, geometry: { type: "Point", coordinates: at } });
    (m.getSource("arcs") as GeoJSONSource | undefined)?.setData({ type: "FeatureCollection", features: lines });
    (m.getSource("dots") as GeoJSONSource | undefined)?.setData({ type: "FeatureCollection", features: dots });
  };

  useEffect(() => {
    if (!el.current) return;
    const m = startMap({
      container: el.current,
      style: { version: 8, glyphs: ONLINE_FONTS, sources: {}, layers: [{ id: "bg", type: "background", paint: { "background-color": cssVar("--surface") } }] },
      center: [170, -5], zoom: 0.9, minZoom: 0.3, maxZoom: 8, dragRotate: false, pitchWithRotate: false, renderWorldCopies: true,
      attributionControl: { compact: true, customAttribution: "Borders: Natural Earth" },
    });
    if (!m) return;
    quietMapErrors(m);
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    map.current = m;
    m.on("load", async () => {
      const shapes = await countryShapes().catch(() => null);
      if (map.current !== m) return;
      if (shapes) {
        m.addSource("countries", { type: "geojson", data: shapes });
        m.addLayer({ id: "fill", type: "fill", source: "countries", paint: { "fill-color": cssVar("--no-data") } });
        m.addLayer({ id: "line", type: "line", source: "countries", paint: { "line-color": cssVar("--surface"), "line-width": 0.45 } });
      }
      m.addSource("arcs", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      m.addLayer({ id: "arcs", type: "line", source: "arcs", layout: { "line-cap": "round" },
        paint: { "line-color": cssVar("--series-1"), "line-opacity": 0.7, "line-width": ["get", "w"] } });
      m.addSource("dots", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      m.addLayer({ id: "dots", type: "circle", source: "dots", paint: {
        "circle-radius": ["get", "r"], "circle-color": ["case", ["boolean", ["get", "home"], false], cssVar("--series-8"), cssVar("--series-1")],
        "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 1.2 } });
      m.addLayer({ id: "labels", type: "symbol", source: "dots", layout: { "text-field": ["get", "label"], "text-size": 11,
        "text-offset": [0, 1.1], "text-anchor": "top", "text-font": ["Noto Sans Regular"] },
        paint: { "text-color": cssVar("--ink-2"), "text-halo-color": cssVar("--surface"), "text-halo-width": 1.2 } });
      const pop = new maplibregl.Popup({ closeButton: false, closeOnClick: false });
      for (const id of ["arcs", "dots"]) {
        m.on("mousemove", id, (e) => {
          const f = e.features?.[0];
          if (!f) return;
          m.getCanvas().style.cursor = "pointer";
          pop.setLngLat(e.lngLat).setText(String(f.properties?.text ?? f.properties?.label ?? "")).addTo(m);
        });
        m.on("mouseleave", id, () => { m.getCanvas().style.cursor = ""; pop.remove(); });
        m.on("click", id, (e) => { const f = e.features?.[0]; if (f?.properties?.id) pickRef.current?.(String(f.properties.id)); });
      }
      ready.current = true;
      paint.current();
      if (shapes) addDetail(m, settings.base_map ?? "online").catch(() => {});
    });
    return () => { ready.current = false; m.remove(); map.current = null; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { paint.current(); }, [data]);

  return <div ref={el} style={{ height, width: "100%", borderRadius: 8, overflow: "hidden", border: "1px solid var(--border)" }}
    role="img" aria-label={data ? `${data.title}: ${data.name}` : "Flows map"} />;
}
