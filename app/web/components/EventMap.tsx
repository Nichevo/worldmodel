"use client";

// The event screen's map: the country shapes, ShakeMap's lines of equal shaking, aftershocks and the epicentre.

import * as maplibregl from "maplibre-gl";
import { useEffect, useRef } from "react";
import { addDetail, ONLINE_FONTS, quietMapErrors } from "@/lib/basemap";
import type { BigEvent, Snapshot } from "@/lib/bigevents";
import { cssVar } from "@/lib/colors";
import { countryShapes } from "@/lib/geo";
import { useSettings } from "@/lib/settings";

export default function EventMap({ ev, snap, height = 340 }: { ev: BigEvent; snap: Snapshot; height?: number }) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const settings = useSettings();

  useEffect(() => {
    if (!el.current || ev.lon == null || ev.lat == null) return;
    const lon = ev.lon, lat = ev.lat;
    const m = new maplibregl.Map({
      container: el.current,
      style: { version: 8, glyphs: ONLINE_FONTS, sources: {}, layers: [{ id: "bg", type: "background", paint: { "background-color": cssVar("--surface") } }] },
      center: [lon, lat], zoom: 6, maxZoom: 13, dragRotate: false, pitchWithRotate: false,
      attributionControl: { compact: true, customAttribution: "Shaking: USGS ShakeMap · Borders: Natural Earth" },
    });
    quietMapErrors(m);
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    map.current = m;
    m.on("load", async () => {
      const shapes = await countryShapes().catch(() => null);
      if (map.current !== m) return;
      if (shapes) {
        m.addSource("countries", { type: "geojson", data: shapes });
        m.addLayer({ id: "fill", type: "fill", source: "countries", paint: { "fill-color": cssVar("--no-data") } });
        m.addLayer({ id: "line", type: "line", source: "countries", paint: { "line-color": cssVar("--surface"), "line-width": 0.6 } });
        addDetail(m, settings.base_map ?? "online").catch(() => {});
      }
      const off = snap.official ?? {};
      const shake = off.shaking ?? { type: "FeatureCollection", features: [] };
      m.addSource("shake", { type: "geojson", data: shake });
      m.addLayer({ id: "shake", type: "line", source: "shake", paint: {
        "line-color": ["coalesce", ["get", "colour"], "#f08c00"] as unknown as maplibregl.ExpressionSpecification,
        "line-width": ["interpolate", ["linear"], ["coalesce", ["get", "mmi"], 4], 3, 1.2, 6, 2.5, 9, 4] as unknown as maplibregl.ExpressionSpecification,
        "line-opacity": 0.95 } });
      m.addLayer({ id: "shake-label", type: "symbol", source: "shake", layout: { "symbol-placement": "line", "text-field": ["concat", "MMI ", ["to-string", ["get", "mmi"]]] as unknown as maplibregl.ExpressionSpecification,
        "text-font": ["Noto Sans Regular"], "text-size": 10 }, paint: { "text-color": "#333", "text-halo-color": "#fff", "text-halo-width": 1.5 } });
      const after: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: (off.aftershocks ?? []).map((a) => ({
        type: "Feature", properties: { mag: a.mag, label: `M${a.mag} ${a.time.slice(0, 16).replace("T", " ")} UTC` }, geometry: { type: "Point", coordinates: [a.lon, a.lat] } })) };
      m.addSource("after", { type: "geojson", data: after });
      m.addLayer({ id: "after", type: "circle", source: "after", paint: {
        "circle-radius": ["interpolate", ["linear"], ["get", "mag"], 4, 3, 6, 8, 7, 12] as unknown as maplibregl.ExpressionSpecification,
        "circle-color": "rgba(0,0,0,0)", "circle-stroke-color": "#222", "circle-stroke-width": 1.2 } });
      m.addSource("main", { type: "geojson", data: { type: "Feature", properties: {}, geometry: { type: "Point", coordinates: [lon, lat] } } });
      m.addLayer({ id: "main", type: "symbol", source: "main", layout: { "text-field": "★", "text-font": ["Noto Sans Regular"], "text-size": 30, "text-allow-overlap": true },
        paint: { "text-color": "#fff", "text-halo-color": "#111", "text-halo-width": 2 } });
      const pop = new maplibregl.Popup({ closeButton: false, closeOnClick: false });
      m.on("mousemove", "after", (e) => { const f = e.features?.[0]; if (f) pop.setLngLat(e.lngLat).setText(String(f.properties?.label ?? "")).addTo(m); });
      m.on("mouseleave", "after", () => pop.remove());
      // fit the strong shaking (or the aftershocks) round the point
      const pts: number[][] = [];
      for (const f of shake.features) {
        const p = f.properties as { mmi?: number } | null;
        if ((p?.mmi ?? 0) >= 5 && f.geometry.type === "MultiLineString") for (const ln of f.geometry.coordinates) pts.push(...ln);
      }
      for (const f of after.features) pts.push((f.geometry as GeoJSON.Point).coordinates);
      if (pts.length > 1) {
        const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
        m.fitBounds([[Math.min(lon, ...xs), Math.min(lat, ...ys)], [Math.max(lon, ...xs), Math.max(lat, ...ys)]], { padding: 24, maxZoom: 9, duration: 0 });
      } else m.jumpTo({ center: [lon, lat], zoom: ev.kind === "EQ" ? 7 : 6 });
    });
    return () => { m.remove(); map.current = null; };
  }, [ev.id, snap.at]); // eslint-disable-line react-hooks/exhaustive-deps

  return <div ref={el} style={{ height, width: "100%", borderRadius: 6, overflow: "hidden" }} aria-label={`Map of ${ev.name}`} />;
}
