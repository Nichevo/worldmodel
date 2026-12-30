"use client";

// The city in 3D: OpenFreeMap's streets with buildings raised to their heights (Overture Maps' buildings coloured
// by what they are, or the map detail's buildings coloured by height) and lit from where the sun is at the hour
// shown; suburbs coloured by a census figure or by how busy their nearest counting place is against its own
// average; the main roads coloured by their speed, one line each way; road counters as dots, and on top of them the
// cameras, each a ringed camera sign.

import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource } from "maplibre-gl";
import { useEffect, useRef, useState } from "react";
import { addPmtilesProtocol, quietMapErrors } from "@/lib/basemap";
import { buildingColour, busyExpression, isRoadCam, rampFor, sunAt, type Place, type Roads, type Suburbs, type Webcam } from "@/lib/cityinside";
import { startMap } from "@/lib/startmap";

export type MapColour = { kind: "busy" } | { kind: "measure"; id: string; breaks: number[] } | { kind: "none" };
export type Camera = { lon: number; lat: number; zoom: number; bearing: number; pitch: number };

export type RoadLine = Roads["features"][number] & { colour: string };

type Props = {
  lat: number; lon: number; km: number; dark: boolean; hour: number; hx: number; kinds: string | null; from: Camera | null; outlines: boolean; skyline: GeoJSON.FeatureCollection | null;
  suburbs: Suburbs | null; suburbPct: Record<string, number | null>; colour: MapColour;
  roads: RoadLine[];
  webcams: Webcam[]; places: (Place & { pct: number | null; colour: string })[]; shows: (p: Place) => boolean; picked: string[]; suburb: string | null;
  onSuburb: (id: string) => void; onPlace: (id: string) => void; onKinds?: (ok: boolean) => void;
};

const STYLE = (dark: boolean) => `https://tiles.openfreemap.org/styles/${dark ? "dark" : "positron"}`;
// Building tiles carry buildings with heights only at zoom 14 (the map detail and Overture alike). Further out the
// city's skyline (its buildings 8 m or taller within 10 km, read once by the server from those tiles) stands in, so
// a whole city centre is 3D from about zoom 10.
const SKYLINE_FROM = 9.5;
const DETAIL_FROM = 14;
const WEBCAM = "#1098ad";
const KINDS_FROM = 14;

function boxAround(lat: number, lon: number, km: number): [[number, number], [number, number]] {
  const dLat = km / 111.32, dLon = km / (111.32 * Math.cos((lat * Math.PI) / 180));
  return [[lon - dLon, lat - dLat], [lon + dLon, lat + dLat]];
}


// A camera, 20 by 14, drawn at three times its size.
function cameraSign(colour: string): ImageData {
  const c = document.createElement("canvas");
  c.width = 60; c.height = 42;
  const x = c.getContext("2d")!;
  x.scale(3, 3);
  x.fillStyle = colour;
  x.beginPath(); x.roundRect(3, 3, 9.5, 8, 1.6); x.fill();
  x.beginPath(); x.moveTo(13.2, 6.4); x.lineTo(17, 3.8); x.lineTo(17, 10.2); x.lineTo(13.2, 7.6); x.closePath(); x.fill();
  return x.getImageData(0, 0, 60, 42);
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
  for (const id of ["inside-buildings", "inside-buildings-tall"]) {
    if (!m.getLayer(id)) continue;
    // Taller buildings lighter, so the centre stands out; warm at sunrise and sunset, lit windows at night.
    const [low, high] = up
      ? (sun.altitude < 12 ? (dark ? ["#5a4a44", "#ffc58a"] : ["#d8c8b8", "#f2a65a"]) : (dark ? ["#4a5263", "#c9d6ee"] : ["#d6d3cd", "#8fa6c8"]))
      : (dark ? ["#262c44", "#f2c46d"] : ["#a7adbd", "#5b6a8f"]);
    m.setPaintProperty(id, "fill-extrusion-color",
      ["interpolate", ["linear"], ["coalesce", ["get", "render_height"], ["get", "h"], 6], 0, low, 40, high]);
  }
}

export default function CityInsideMap(p: Props) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const ready = useRef(false);
  const props = useRef(p);
  props.current = p;
  const draw = useRef<() => void>(() => {});
  const roadsSet = useRef("");
  const skySet = useRef<GeoJSON.FeatureCollection | null>(null);
  const view = useRef<{ lon: number; lat: number; zoom: number; bearing: number; pitch: number } | null>(null);  // kept when dark/light redraws the map
  const [kindsFailed, setKindsFailed] = useState(false);
  const useKinds = !!p.kinds && !kindsFailed;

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
      const ramp = rampFor(c.id);
      const e: unknown[] = ["step", ["coalesce", ["to-number", ["get", c.id]], -1e12], ramp[0]];
      c.breaks.forEach((b, i) => e.push(b + i * 1e-9, ramp[i + 1]));
      fill = ["case", ["==", ["typeof", ["get", c.id]], "number"], e, "#3b404a"];
    }
    if (m.getLayer("inside-suburb-fill")) {
      m.setPaintProperty("inside-suburb-fill", "fill-color", fill as maplibregl.ExpressionSpecification);
      m.setPaintProperty("inside-suburb-fill", "fill-opacity", c.kind === "none" ? 0 : c.kind === "busy" ? 0.32 : 0.55);
      m.setPaintProperty("inside-suburb-line", "line-color", q.dark ? "#8892a6" : "#5b6270");
      m.setLayoutProperty("inside-suburb-line", "visibility", q.outlines ? "visible" : "none");
    }
    const tall = (h: unknown) => ["*", q.hx, h] as unknown as maplibregl.ExpressionSpecification;
    if (m.getLayer("inside-buildings")) {
      m.setPaintProperty("inside-buildings", "fill-extrusion-height", tall(["coalesce", ["get", "render_height"], 6]));
      m.setPaintProperty("inside-buildings", "fill-extrusion-base", tall(["coalesce", ["get", "render_min_height"], 0]));
    }
    if (m.getLayer("inside-buildings-tall")) {
      m.setPaintProperty("inside-buildings-tall", "fill-extrusion-height", tall(["get", "h"]));
      m.setPaintProperty("inside-buildings-tall", "fill-extrusion-base", tall(["get", "b"]));
      const sky = m.getSource("inside-skyline") as GeoJSONSource | undefined;
      if (sky && q.skyline && skySet.current !== q.skyline) { sky.setData(q.skyline); skySet.current = q.skyline; }
    }
    if (m.getLayer("inside-buildings")) m.setLayerZoomRange("inside-buildings", DETAIL_FROM, useKinds ? KINDS_FROM : 24);
    if (m.getLayer("inside-kinds")) {
      m.setPaintProperty("inside-kinds", "fill-extrusion-height",
        tall(["coalesce", ["get", "height"], ["*", 3.2, ["coalesce", ["get", "num_floors"], 2]]]));
      m.setPaintProperty("inside-kinds", "fill-extrusion-base", tall(["coalesce", ["get", "min_height"], 0]));
      m.setLayoutProperty("inside-kinds", "visibility", useKinds ? "visible" : "none");
    }
    const wanted = `${q.roads.map((r) => r.properties.id + r.colour).join()}|${q.picked.join()}`;
    if (roadsSet.current !== wanted) {
      (m.getSource("inside-roads") as GeoJSONSource | undefined)?.setData({ type: "FeatureCollection", features: q.roads.map((r) => ({
        type: "Feature", geometry: r.geometry, properties: { id: r.properties.id, km: r.properties.km, colour: r.colour, picked: q.picked.includes(r.properties.id) } })) });
      roadsSet.current = wanted;
    }
    const pts = (camera: boolean) => ({ type: "FeatureCollection" as const, features: q.places.filter((x) => x.kind === (camera ? "camera" : "road") && (q.shows(x) || q.picked.includes(x.id)))
      .map((x) => ({ type: "Feature" as const, geometry: { type: "Point" as const, coordinates: [x.lon, x.lat] },
        properties: { id: x.id, colour: x.colour, hourly: x.hourly, down: !!x.missed, web: false, picked: q.picked.includes(x.id), name: x.name ?? "" } })) });
    const cams = pts(true);
    for (const w of q.webcams) {
      cams.features.push({ type: "Feature", geometry: { type: "Point", coordinates: [w.lon, w.lat] },
        properties: { id: w.id, colour: "#7d8697", hourly: false, down: false, web: !isRoadCam(w), picked: q.picked.includes(w.id), name: w.cam.name ?? "" } });
    }
    (m.getSource("inside-places") as GeoJSONSource | undefined)?.setData(pts(false));
    (m.getSource("inside-cameras") as GeoJSONSource | undefined)?.setData(cams);
  };

  useEffect(() => {
    if (!el.current) return;
    const q = props.current;
    addPmtilesProtocol();
    const start = view.current ?? q.from ?? { lon: q.lon, lat: q.lat, zoom: 12.6, bearing: -18, pitch: 58 };
    const m = startMap({
      container: el.current, style: STYLE(q.dark), center: [start.lon, start.lat], zoom: start.zoom, pitch: start.pitch, bearing: start.bearing, maxPitch: 75,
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
        // One line each way, on the left of the way it goes (New Zealand drives on the left); shorter stretches on top.
        const wide = (z10: number, z15: number) => ["interpolate", ["linear"], ["zoom"], 10, z10, 15, z15] as unknown as maplibregl.ExpressionSpecification;
        m.addSource("inside-roads", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
        const line = { "line-cap": "round", "line-join": "round", "line-sort-key": ["-", 0, ["get", "km"]] } as maplibregl.LineLayerSpecification["layout"];
        const speeds = { "line-color": ["get", "colour"], "line-width": wide(4, 11), "line-offset": wide(-3, -9) } as maplibregl.LineLayerSpecification["paint"];
        m.addLayer({ id: "inside-road", type: "line", source: "inside-roads", layout: line, paint: speeds }, firstLabel);
        m.addLayer({ id: "inside-road-picked", type: "line", source: "inside-roads", filter: ["get", "picked"], layout: line,
          paint: { "line-color": q.dark ? "#ffffff" : "#212529", "line-width": wide(8, 17), "line-offset": wide(-3, -9) } }, firstLabel);
        m.addLayer({ id: "inside-road-top", type: "line", source: "inside-roads", filter: ["get", "picked"], layout: line, paint: speeds }, firstLabel);
        m.addSource("inside-skyline", { type: "geojson", data: q.skyline ?? { type: "FeatureCollection", features: [] } });
        m.addLayer({ id: "inside-buildings-tall", type: "fill-extrusion", source: "inside-skyline", minzoom: SKYLINE_FROM, maxzoom: DETAIL_FROM,
          paint: { "fill-extrusion-color": "#59606e", "fill-extrusion-height": ["get", "h"], "fill-extrusion-base": ["get", "b"],
            "fill-extrusion-opacity": 0.92, "fill-extrusion-vertical-gradient": true } });
        m.addLayer({ id: "inside-buildings", type: "fill-extrusion", source: src, "source-layer": "building", minzoom: DETAIL_FROM,
          paint: {
            "fill-extrusion-color": "#59606e",
            "fill-extrusion-height": ["coalesce", ["get", "render_height"], 6],
            "fill-extrusion-base": ["coalesce", ["get", "render_min_height"], 0],
            "fill-extrusion-opacity": 0.92,
            "fill-extrusion-vertical-gradient": true,
          } });
        if (q.kinds) {
          m.addSource("inside-overture", { type: "vector", url: `pmtiles://${q.kinds}`, attribution: "Buildings: Overture Maps Foundation (ODbL)" });
          m.addLayer({ id: "inside-kinds", type: "fill-extrusion", source: "inside-overture", "source-layer": "building", minzoom: KINDS_FROM,
            filter: ["!=", ["get", "is_underground"], true],
            paint: {
              "fill-extrusion-color": buildingColour(q.dark),
              "fill-extrusion-height": 6,
              "fill-extrusion-opacity": 0.93,
              "fill-extrusion-vertical-gradient": true,
            } });
          m.on("error", (e) => {
            const sid = (e as unknown as { sourceId?: string }).sourceId;
            if (sid === "inside-overture") { setKindsFailed(true); props.current.onKinds?.(false); }
          });
        }
        m.addSource("inside-places", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
        m.addLayer({ id: "inside-place-glow", type: "circle", source: "inside-places", filter: ["any", ["get", "hourly"], ["get", "picked"]],
          paint: { "circle-radius": ["case", ["get", "picked"], 22, 14], "circle-color": ["get", "colour"], "circle-blur": 1, "circle-opacity": 0.75 } });
        m.addLayer({ id: "inside-place-dot", type: "circle", source: "inside-places",
          paint: { "circle-radius": ["case", ["get", "picked"], 7, ["get", "hourly"], 5, 3], "circle-color": ["get", "colour"],
            "circle-stroke-color": ["case", ["get", "picked"], "#ffffff", props.current.dark ? "rgba(0,0,0,0)" : "#ffffff"],
            "circle-stroke-width": ["case", ["get", "picked"], 2.5, props.current.dark ? 0 : 1] } });
        // Road cameras: a disc with a camera on it, ringed in the colour of how busy it is now. Webcams: a teal disc.
        const grow = (z9: number, z12: number, z15: number) => ["interpolate", ["linear"], ["zoom"], 9, z9, 12, z12, 15, z15] as unknown as maplibregl.ExpressionSpecification;
        const picked = (a: number, b: number) => ["case", ["get", "picked"], a, b] as unknown as maplibregl.ExpressionSpecification;
        const sign = q.dark ? "#ffffff" : "#212529";
        if (!m.hasImage("inside-camera")) m.addImage("inside-camera", cameraSign(sign), { pixelRatio: 3 });
        if (!m.hasImage("inside-webcam")) m.addImage("inside-webcam", cameraSign("#ffffff"), { pixelRatio: 3 });
        m.addSource("inside-cameras", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
        m.addLayer({ id: "inside-camera-ring", type: "circle", source: "inside-cameras",
          paint: { "circle-radius": ["interpolate", ["linear"], ["zoom"], 9, picked(8, 5), 12, picked(13, 9), 15, picked(16, 12)] as unknown as maplibregl.ExpressionSpecification,
            "circle-color": ["case", ["get", "web"], WEBCAM, q.dark ? "#12151c" : "#ffffff"], "circle-opacity": ["case", ["get", "down"], 0.55, 1], "circle-stroke-opacity": ["case", ["get", "down"], 0.45, 1],
            "circle-stroke-color": ["case", ["get", "picked"], "#ff922b", ["get", "web"], "#ffffff", ["get", "colour"]], "circle-stroke-width": ["case", ["get", "picked"], 4, ["get", "web"], 1.5, 2.5] } });
        m.addLayer({ id: "inside-camera", type: "symbol", source: "inside-cameras",
          layout: { "icon-image": ["case", ["get", "web"], "inside-webcam", "inside-camera"], "icon-size": grow(0.5, 0.85, 1.1), "icon-allow-overlap": true, "icon-ignore-placement": true },
          paint: { "icon-opacity": ["case", ["get", "down"], 0.4, 1] } });
        for (const source of ["inside-places", "inside-cameras"]) {
          m.addLayer({ id: `${source}-label`, type: "symbol", source, filter: ["get", "picked"],
            layout: { "text-field": ["get", "name"], "text-size": 12, "text-offset": [0, 1.5], "text-anchor": "top", "text-font": ["Noto Sans Regular"] },
            paint: { "text-color": sign, "text-halo-color": q.dark ? "#000000" : "#ffffff", "text-halo-width": 1.4 } });
        }
      }
      ready.current = true;
      draw.current();
      // Came from the main map: tilt down into the city from where you were looking.
      if (q.from && !view.current) m.easeTo({ zoom: Math.min(Math.max(q.from.zoom + 1.5, 11.5), 15.5), pitch: 58, bearing: q.from.bearing || -18, duration: 2600 });
    };
    m.on("load", setup);
    m.on("click", (e) => {
      const at = (layers: string[]) => m.queryRenderedFeatures(e.point, { layers })[0];
      const hit = at(["inside-camera-ring"]) ?? at(["inside-place-dot", "inside-place-glow"]);
      if (hit) return props.current.onPlace(String(hit.properties?.id));
      const near: [maplibregl.PointLike, maplibregl.PointLike] = [[e.point.x - 4, e.point.y - 4], [e.point.x + 4, e.point.y + 4]];
      const road = m.queryRenderedFeatures(near, { layers: ["inside-road"] })[0];
      if (road) return props.current.onPlace(String(road.properties?.id));
      const sub = m.queryRenderedFeatures(e.point, { layers: ["inside-suburb-fill"] })[0];
      if (sub) props.current.onSuburb(String(sub.properties?.id));
    });
    for (const layer of ["inside-camera-ring", "inside-place-dot", "inside-road", "inside-suburb-fill"]) {
      m.on("mouseenter", layer, () => { m.getCanvas().style.cursor = "pointer"; });
      m.on("mouseleave", layer, () => { m.getCanvas().style.cursor = ""; });
    }
    return () => {
      if (ready.current) { const at = m.getCenter(); view.current = { lon: at.lng, lat: at.lat, zoom: m.getZoom(), bearing: m.getBearing(), pitch: m.getPitch() }; }
      ready.current = false; skySet.current = null; roadsSet.current = ""; m.remove(); map.current = null;
    };
  }, [p.dark, p.kinds]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { draw.current(); });

  const whole = () => map.current?.fitBounds(boxAround(p.lat, p.lon, p.km), { pitch: 50, bearing: -18, duration: 900 });
  const centre = () => map.current?.easeTo({ center: [p.lon, p.lat], zoom: 12.6, pitch: 58, bearing: -18, duration: 900 });
  return (
    <div style={{ position: "absolute", inset: 0 }}>
      <div ref={el} className="inside-map" aria-label="The city in 3D, with its suburbs, main roads and counting places" />
      <span className="seg sub inside-view-btns">
        <button onClick={centre}>Centre in 3D</button>
        <button onClick={whole}>Whole city</button>
      </span>
    </div>
  );
}
