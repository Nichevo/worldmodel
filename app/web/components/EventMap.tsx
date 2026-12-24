"use client";

// The event screen's map: the country shapes, ShakeMap's lines of equal shaking, aftershocks and the epicentre; for a
// cyclone its track, forecast cone and wind areas (GDACS); and a weather or satellite picture under them when one is picked.

import * as maplibregl from "maplibre-gl";
import { useEffect, useRef, useState } from "react";
import type { RasterTiles } from "@/components/WorldMap";
import { addDetail, ONLINE_FONTS, quietMapErrors } from "@/lib/basemap";
import { type BigEvent, type Snapshot, STORM_WIND } from "@/lib/bigevents";
import { cssVar } from "@/lib/colors";
import { countryShapes } from "@/lib/geo";
import { useSettings } from "@/lib/settings";
import { timeText, utc } from "@/lib/format";
import { startMap } from "@/lib/startmap";

const X = (e: unknown) => e as maplibregl.ExpressionSpecification;

export default function EventMap({ ev, snap, height = 340, rasters = [] }: { ev: BigEvent; snap: Snapshot; height?: number; rasters?: RasterTiles[] }) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const [ready, setReady] = useState<maplibregl.Map | null>(null);
  const settings = useSettings();

  useEffect(() => {
    if (!el.current || ev.lon == null || ev.lat == null) return;
    const lon = ev.lon, lat = ev.lat;
    const m = startMap({
      container: el.current,
      style: { version: 8, glyphs: ONLINE_FONTS, sources: {}, layers: [{ id: "bg", type: "background", paint: { "background-color": cssVar("--surface") } }] },
      center: [lon, lat], zoom: 6, maxZoom: 13, dragRotate: false, pitchWithRotate: false,
      attributionControl: { compact: true, customAttribution: `${snap.storm ? "Storm: GDACS" : "Shaking: USGS ShakeMap"} · Borders: Natural Earth` },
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
        type: "Feature", properties: { mag: a.mag, label: `M${a.mag} ${timeText(utc(a.time))}` }, geometry: { type: "Point", coordinates: [a.lon, a.lat] } })) };
      m.addSource("after", { type: "geojson", data: after });
      m.addLayer({ id: "after", type: "circle", source: "after", paint: {
        "circle-radius": ["interpolate", ["linear"], ["get", "mag"], 4, 3, 6, 8, 7, 12] as unknown as maplibregl.ExpressionSpecification,
        "circle-color": "rgba(0,0,0,0)", "circle-stroke-color": "#222", "circle-stroke-width": 1.2 } });
      const storm = snap.storm;
      if (storm) {
        const wind = storm.wind ?? { type: "FeatureCollection", features: [] };
        const colour = X(["match", ["get", "level"], ...STORM_WIND.flatMap((w) => [w.level, w.colour]), "#888"]);
        m.addSource("storm-wind", { type: "geojson", data: wind });
        m.addLayer({ id: "storm-wind-fill", type: "fill", source: "storm-wind", paint: { "fill-color": colour, "fill-opacity": 0.16 } });
        m.addLayer({ id: "storm-wind-line", type: "line", source: "storm-wind", paint: { "line-color": colour, "line-width": 1.2, "line-opacity": 0.9 } });
        if (storm.cone) {
          m.addSource("storm-cone", { type: "geojson", data: storm.cone });
          m.addLayer({ id: "storm-cone", type: "fill", source: "storm-cone", paint: { "fill-color": "#ffffff", "fill-opacity": 0.28 } });
          m.addLayer({ id: "storm-cone-line", type: "line", source: "storm-cone", paint: { "line-color": "#334", "line-width": 1, "line-dasharray": [3, 2] } });
        }
        m.addSource("storm-track", { type: "geojson", data: storm.track });
        m.addLayer({ id: "storm-track-halo", type: "line", source: "storm-track", layout: { "line-cap": "round" }, paint: { "line-color": "#fff", "line-width": 5, "line-opacity": 0.8 } });
        m.addLayer({ id: "storm-track", type: "line", source: "storm-track", filter: ["!", ["get", "forecast"]], layout: { "line-cap": "round" },
          paint: { "line-color": "#1d4ed8", "line-width": 2.5 } });
        m.addLayer({ id: "storm-track-ahead", type: "line", source: "storm-track", filter: ["get", "forecast"],
          paint: { "line-color": "#1d4ed8", "line-width": 2.2, "line-dasharray": [2, 1.5] } });
        m.addSource("storm-points", { type: "geojson", data: storm.points });
        m.addLayer({ id: "storm-points", type: "circle", source: "storm-points", paint: { "circle-radius": 3.5, "circle-color": "#1d4ed8", "circle-stroke-color": "#fff", "circle-stroke-width": 1.2 } });
        m.addLayer({ id: "storm-points-label", type: "symbol", source: "storm-points", minzoom: 4.5, layout: { "text-field": ["get", "label"], "text-font": ["Noto Sans Regular"],
          "text-size": 10, "text-offset": [0.8, 0], "text-anchor": "left", "text-optional": true }, paint: { "text-color": "#1e2a4a", "text-halo-color": "#fff", "text-halo-width": 1.4 } });
        const tip = new maplibregl.Popup({ closeButton: false, closeOnClick: false });
        m.on("mousemove", "storm-points", (e) => { const f = e.features?.[0]; if (f) tip.setLngLat(e.lngLat).setText(`${f.properties?.label} UTC`).addTo(m); });
        m.on("mouseleave", "storm-points", () => tip.remove());
        m.on("mousemove", "storm-track", (e) => { const f = e.features?.[0]; if (f) tip.setLngLat(e.lngLat).setText(String(f.properties?.cat_name ?? "")).addTo(m); });
        m.on("mouseleave", "storm-track", () => tip.remove());
      }
      m.addSource("main", { type: "geojson", data: { type: "Feature", properties: {}, geometry: { type: "Point", coordinates: [lon, lat] } } });
      m.addLayer({ id: "main", type: "symbol", source: "main", layout: { "text-field": "★", "text-font": ["Noto Sans Regular"], "text-size": 30, "text-allow-overlap": true },
        paint: { "text-color": "#fff", "text-halo-color": "#111", "text-halo-width": 2 } });
      const pop = new maplibregl.Popup({ closeButton: false, closeOnClick: false });
      m.on("mousemove", "after", (e) => { const f = e.features?.[0]; if (f) pop.setLngLat(e.lngLat).setText(String(f.properties?.label ?? "")).addTo(m); });
      m.on("mouseleave", "after", () => pop.remove());
      // fit the storm's track and cone, or the strong shaking (or the aftershocks), round the point
      const pts: number[][] = [];
      if (storm) {
        const add = (c: unknown): void => { if (Array.isArray(c) && typeof c[0] === "number") pts.push(c as number[]); else if (Array.isArray(c)) c.forEach(add); };
        for (const fc of [storm.track, storm.points, storm.cone]) for (const f of fc?.features ?? []) add((f.geometry as GeoJSON.LineString).coordinates);
      }
      for (const f of shake.features) {
        const p = f.properties as { mmi?: number } | null;
        if ((p?.mmi ?? 0) >= 5 && f.geometry.type === "MultiLineString") for (const ln of f.geometry.coordinates) pts.push(...ln);
      }
      for (const f of after.features) pts.push((f.geometry as GeoJSON.Point).coordinates);
      m.resize(); // the card may have changed size while the shapes loaded
      if (pts.length > 1) {
        const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
        m.fitBounds([[Math.min(lon, ...xs), Math.min(lat, ...ys)], [Math.max(lon, ...xs), Math.max(lat, ...ys)]], { padding: { top: 24, left: 24, right: 24, bottom: 40 }, maxZoom: 9, duration: 0 });
        // the sources' line starts folded, so it does not hide the bottom of the track
        m.getContainer().querySelector(".maplibregl-ctrl-attrib")?.classList.remove("maplibregl-compact-show");
      } else m.jumpTo({ center: [lon, lat], zoom: ev.kind === "EQ" ? 7 : 6 });
      setReady(m);
    });
    return () => { m.remove(); map.current = null; setReady(null); };
  }, [ev.id, snap.at]); // eslint-disable-line react-hooks/exhaustive-deps

  // the picked weather or satellite picture, under the storm, shaking and points
  useEffect(() => {
    const m = ready;
    if (!m) return;
    const ids = rasters.map((_, i) => `wx-${i}`);
    const under = ["storm-wind-fill", "shake"].find((id) => m.getLayer(id));
    rasters.forEach((r, i) => {
      const id = ids[i];
      m.addSource(id, { type: "raster", tiles: [r.tiles], tileSize: 256, maxzoom: r.maxzoom ?? 9, attribution: r.attribution });
      m.addLayer({ id, type: "raster", source: id, paint: { "raster-opacity": r.opacity ?? 0.9, "raster-fade-duration": 0 } }, under);
    });
    return () => {
      if (map.current !== m) return;
      for (const id of ids) { if (m.getLayer(id)) m.removeLayer(id); if (m.getSource(id)) m.removeSource(id); }
    };
  }, [ready, rasters.map((r) => r.tiles).join("|")]); // eslint-disable-line react-hooks/exhaustive-deps

  return <div ref={el} style={{ height, width: "100%", borderRadius: 6, overflow: "hidden" }} aria-label={`Map of ${ev.name}`} />;
}
