"use client";

// The city in 3D: OpenFreeMap's streets with buildings raised to their mapped heights and lit from where the sun
// is at the hour shown, suburbs coloured by a census figure or by how busy their nearest counting place is
// against its own average, and the counting places themselves as glowing dots (cameras with a ring).

import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource } from "maplibre-gl";
import { useEffect, useRef } from "react";
import { quietMapErrors } from "@/lib/basemap";
import { busyExpression, RAMP, sunAt, type Place, type Suburbs } from "@/lib/cityinside";
import { startMap } from "@/lib/startmap";

export type MapColour = { kind: "busy" } | { kind: "measure"; id: string; breaks: number[] } | { kind: "none" };

type Props = {
  lat: number; lon: number; km: number; dark: boolean; hour: number;
  suburbs: Suburbs | null; suburbPct: Record<string, number | null>; colour: MapColour;
  places: (Place & { pct: number | null; colour: string })[]; picked: string[]; suburb: string | null;
  onSuburb: (id: string) => void; onPlace: (id: string) => void;
};

const STYLE = (dark: boolean) => `https://tiles.openfreemap.org/styles/${dark ? "dark" : "positron"}`;

function boxAround(lat: number, lon: number, km: number): [[number, number], [number, number]] {
  const dLat = km / 111.32, dLon = km / (111.32 * Math.cos((lat * Math.PI) / 180));
  return [[lon - dLon, lat - dLat], [lon + dLon, lat + dLat]];
}

function light(m: maplibregl.Map, hour: number, lat: number, dark: boolean) {
  const sun = sunAt(hour + 0.5, lat);
  const up = sun.altitude > 0;
  m.setLight({
    anchor: "map",
    position: [1.3, sun.azimuth, Math.max(10, Math.min(88, 90 - sun.altitude))],
    color: up ? (sun.altitude < 12 ? "#ffc58a" : "#fff6e6") : "#8fa6ff",
    intensity: up ? (dark ? 0.55 : 0.45) : 0.25,
  });
  if (m.getLayer("inside-buildings")) {
    // Taller buildings lighter, so the centre stands out; warm at sunrise and sunset, lit windows at night.
    const [low, high] = up
      ? (sun.altitude < 12 ? (dark ? ["#5a4a44", "#ffc58a"] : ["#d8c8b8", "#f2a65a"]) : (dark ? ["#4a5263", "#c9d6ee"] : ["#d6d3cd", "#8fa6c8"]))
      : (dark ? ["#262c44", "#f2c46d"] : ["#a7adbd", "#5b6a8f"]);
    m.setPaintProperty("inside-buildings", "fill-extrusion-color",
      ["interpolate", ["linear"], ["coalesce", ["get", "render_height"], 6], 0, low, 40, high]);
  }
}

export default function CityInsideMap(p: Props) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const ready = useRef(false);
  const props = useRef(p);
  props.current = p;
  const draw = useRef<() => void>(() => {});

  draw.current = () => {
    const m = map.current;
    if (!m || !ready.current) return;
    const q = props.current;
    light(m, q.hour, q.lat, q.dark);
    const feats = (q.suburbs?.features ?? []).map((f) => ({
      ...f, properties: { ...f.properties, pct: q.suburbPct[f.properties.id] ?? null, picked: f.properties.id === q.suburb },
    }));
    (m.getSource("inside-suburbs") as GeoJSONSource | undefined)?.setData({ type: "FeatureCollection", features: feats } as GeoJSON.FeatureCollection);
    const c = q.colour;
    let fill: unknown = "rgba(0,0,0,0)";
    if (c.kind === "busy") fill = busyExpression();
    else if (c.kind === "measure" && c.breaks.length) {
      const e: unknown[] = ["step", ["coalesce", ["to-number", ["get", c.id]], -1e12], RAMP[0]];
      c.breaks.forEach((b, i) => e.push(b + i * 1e-9, RAMP[i + 1]));
      fill = ["case", ["==", ["typeof", ["get", c.id]], "number"], e, "#3b404a"];
    }
    if (m.getLayer("inside-suburb-fill")) {
      m.setPaintProperty("inside-suburb-fill", "fill-color", fill as maplibregl.ExpressionSpecification);
      m.setPaintProperty("inside-suburb-fill", "fill-opacity", c.kind === "none" ? 0 : c.kind === "busy" ? 0.32 : 0.5);
      m.setPaintProperty("inside-suburb-line", "line-color", q.dark ? "#8892a6" : "#5b6270");
    }
    const pts = q.places.map((x) => ({ type: "Feature" as const, geometry: { type: "Point" as const, coordinates: [x.lon, x.lat] },
      properties: { id: x.id, colour: x.colour, camera: x.kind === "camera", picked: q.picked.includes(x.id), name: x.name ?? "" } }));
    (m.getSource("inside-places") as GeoJSONSource | undefined)?.setData({ type: "FeatureCollection", features: pts });
  };

  useEffect(() => {
    if (!el.current) return;
    const q = props.current;
    const m = startMap({
      container: el.current, style: STYLE(q.dark), center: [q.lon, q.lat], zoom: 13.2, pitch: 58, bearing: -18, maxPitch: 75,
      attributionControl: { compact: true, customAttribution: "Suburbs: Stats NZ / ONS (CC BY 4.0)" },
    });
    if (!m) return;
    quietMapErrors(m);
    m.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), "top-right");
    map.current = m;
    const setup = () => {
      const style = m.getStyle();
      const src = Object.keys(style.sources).find((s) => s === "openmaptiles") ?? Object.keys(style.sources)[0];
      if (m.getLayer("building")) m.setLayoutProperty("building", "visibility", "none");
      if (!m.getSource("inside-suburbs")) {
        const firstLabel = style.layers.find((l) => l.type === "symbol")?.id;
        m.addSource("inside-suburbs", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
        m.addLayer({ id: "inside-suburb-fill", type: "fill", source: "inside-suburbs", paint: { "fill-color": "rgba(0,0,0,0)", "fill-opacity": 0.4 } }, firstLabel);
        m.addLayer({ id: "inside-suburb-line", type: "line", source: "inside-suburbs",
          paint: { "line-color": "#8892a6", "line-width": ["case", ["get", "picked"], 3, 0.6], "line-opacity": ["case", ["get", "picked"], 1, 0.55] } }, firstLabel);
        m.addLayer({ id: "inside-buildings", type: "fill-extrusion", source: src, "source-layer": "building", minzoom: 12,
          paint: {
            "fill-extrusion-color": "#59606e",
            "fill-extrusion-height": ["coalesce", ["get", "render_height"], 6],
            "fill-extrusion-base": ["coalesce", ["get", "render_min_height"], 0],
            "fill-extrusion-opacity": 0.92,
            "fill-extrusion-vertical-gradient": true,
          } });
        m.addSource("inside-places", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
        m.addLayer({ id: "inside-place-glow", type: "circle", source: "inside-places",
          paint: { "circle-radius": ["case", ["get", "picked"], 22, 14], "circle-color": ["get", "colour"], "circle-blur": 1, "circle-opacity": 0.75 } });
        m.addLayer({ id: "inside-place-dot", type: "circle", source: "inside-places",
          paint: { "circle-radius": ["case", ["get", "picked"], 7, 5], "circle-color": ["get", "colour"],
            "circle-stroke-color": ["case", ["get", "picked"], "#ffffff", ["get", "camera"], "#e9ecef", "rgba(0,0,0,0)"],
            "circle-stroke-width": ["case", ["get", "picked"], 2.5, ["get", "camera"], 1.5, 0] } });
        m.addLayer({ id: "inside-place-label", type: "symbol", source: "inside-places", filter: ["get", "picked"],
          layout: { "text-field": ["get", "name"], "text-size": 12, "text-offset": [0, 1.3], "text-anchor": "top", "text-font": ["Noto Sans Regular"] },
          paint: { "text-color": "#ffffff", "text-halo-color": "#000000", "text-halo-width": 1.4 } });
      }
      ready.current = true;
      draw.current();
    };
    m.on("load", setup);
    m.on("click", (e) => {
      const hit = m.queryRenderedFeatures(e.point, { layers: ["inside-place-dot", "inside-place-glow"] })[0];
      if (hit) return props.current.onPlace(String(hit.properties?.id));
      const sub = m.queryRenderedFeatures(e.point, { layers: ["inside-suburb-fill"] })[0];
      if (sub) props.current.onSuburb(String(sub.properties?.id));
    });
    for (const layer of ["inside-place-dot", "inside-suburb-fill"]) {
      m.on("mouseenter", layer, () => { m.getCanvas().style.cursor = "pointer"; });
      m.on("mouseleave", layer, () => { m.getCanvas().style.cursor = ""; });
    }
    return () => { ready.current = false; m.remove(); map.current = null; };
  }, [p.dark]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { draw.current(); });

  const whole = () => map.current?.fitBounds(boxAround(p.lat, p.lon, p.km), { pitch: 45, bearing: -18, duration: 900 });
  const centre = () => map.current?.easeTo({ center: [p.lon, p.lat], zoom: 13.2, pitch: 58, bearing: -18, duration: 900 });
  return (
    <div style={{ position: "relative" }}>
      <div ref={el} className="inside-map" aria-label="The city in 3D, with its suburbs and counting places" />
      <span className="seg sub inside-view-btns">
        <button onClick={centre}>Centre in 3D</button>
        <button onClick={whole}>Whole city</button>
      </span>
    </div>
  );
}
