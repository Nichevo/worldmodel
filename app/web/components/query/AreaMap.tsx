"use client";

// The Query page's map: draw an area (a circle, a box or a free shape, or take the map's view) and
// see the rows that have a place as dots. The same country shapes and map detail as the big map.

import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource } from "maplibre-gl";
import { useEffect, useRef, useState } from "react";
import { addDetail, ONLINE_FONTS, quietMapErrors } from "@/lib/basemap";
import { cssVar } from "@/lib/colors";
import { countryShapes } from "@/lib/geo";
import type { Area, Row } from "@/lib/query";
import { useSettings } from "@/lib/settings";

type Mode = "" | "circle" | "box" | "shape";
const EARTH_KM = 6371;

function kmBetween(a: [number, number], b: [number, number]): number {
  const [l1, p1] = [a[0] * Math.PI / 180, a[1] * Math.PI / 180];
  const [l2, p2] = [b[0] * Math.PI / 180, b[1] * Math.PI / 180];
  const h = Math.sin((p2 - p1) / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin((l2 - l1) / 2) ** 2;
  return 2 * EARTH_KM * Math.asin(Math.min(1, Math.sqrt(h)));
}

// A circle on the ground as a ring of points, for drawing.
function circleRing(lon: number, lat: number, km: number): [number, number][] {
  const d = km / EARTH_KM, p1 = lat * Math.PI / 180, l1 = lon * Math.PI / 180;
  const out: [number, number][] = [];
  for (let i = 0; i <= 72; i++) {
    const b = (i * 5 * Math.PI) / 180;
    const p2 = Math.asin(Math.sin(p1) * Math.cos(d) + Math.cos(p1) * Math.sin(d) * Math.cos(b));
    const l2 = l1 + Math.atan2(Math.sin(b) * Math.sin(d) * Math.cos(p1), Math.cos(d) - Math.sin(p1) * Math.sin(p2));
    let lon2 = (l2 * 180) / Math.PI;
    while (lon2 - lon > 180) lon2 -= 360;
    while (lon - lon2 > 180) lon2 += 360;
    out.push([lon2, Math.max(-89.9, Math.min(89.9, (p2 * 180) / Math.PI))]);
  }
  return out;
}

export function areaFeature(a: Area): GeoJSON.Feature {
  let ring: [number, number][];
  if (a.kind === "circle") ring = circleRing(a.lon, a.lat, a.km);
  else if (a.kind === "box") {
    const e = a.e < a.w ? a.e + 360 : a.e;
    ring = [[a.w, a.s], [e, a.s], [e, a.n], [a.w, a.n], [a.w, a.s]];
  } else {
    const lon0 = a.points[0][0];
    ring = a.points.map(([x, y]) => { let lon = x; while (lon - lon0 > 180) lon -= 360; while (lon0 - lon > 180) lon += 360; return [lon, y] as [number, number]; });
    ring.push(ring[0]);
  }
  return { type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [ring] } };
}

export function areaText(a: Area): string {
  if (a.kind === "circle") return `Circle ${Math.round(a.km).toLocaleString()} km around ${a.label || `${a.lat.toFixed(2)}, ${a.lon.toFixed(2)}`}`;
  if (a.kind === "box") return a.label ? `Box: ${a.label}` : `Box ${a.s.toFixed(1)}° to ${a.n.toFixed(1)}°, ${a.w.toFixed(1)}° to ${a.e.toFixed(1)}°`;
  return a.label ? `Shape: ${a.label}` : `Drawn shape (${a.points.length} points)`;
}

export default function AreaMap({ area, onArea, rows, valueKey, height = 380, draw = true }: {
  area: Area | null | undefined; onArea?: (a: Area | null) => void; rows: Row[]; valueKey?: string; height?: number; draw?: boolean;
}) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const ready = useRef(false);
  const settings = useSettings();
  const [mode, setMode] = useState<Mode>("");
  const modeRef = useRef<Mode>("");
  modeRef.current = mode;
  const onAreaRef = useRef(onArea);
  onAreaRef.current = onArea;
  const paint = useRef<() => void>(() => {});
  const fitted = useRef("");

  paint.current = () => {
    const m = map.current;
    if (!m || !ready.current) return;
    (m.getSource("area") as GeoJSONSource | undefined)?.setData({ type: "FeatureCollection", features: area ? [areaFeature(area)] : [] });
    const vals = rows.map((r) => Number(r[valueKey ?? ""])).filter((v) => Number.isFinite(v) && v > 0);
    const max = vals.length ? Math.max(...vals) : 0;
    const pts: GeoJSON.Feature[] = rows.filter((r) => r._lat != null && r._lon != null).slice(0, 5000).map((r) => {
      const v = Number(r[valueKey ?? ""]);
      return { type: "Feature", properties: { name: String(r.name ?? ""), r: max && Number.isFinite(v) && v > 0 ? 3 + 9 * Math.sqrt(v / max) : 4 },
        geometry: { type: "Point", coordinates: [Number(r._lon), Number(r._lat)] } };
    });
    (m.getSource("rows") as GeoJSONSource | undefined)?.setData({ type: "FeatureCollection", features: pts });
    // fit once to what there is to see (the area, else the dots), then leave the view to you
    const key = JSON.stringify(area) + pts.length;
    if (key === fitted.current) return;
    fitted.current = key;
    const coords: number[][] = area ? (areaFeature(area).geometry as GeoJSON.Polygon).coordinates[0] : pts.map((p) => (p.geometry as GeoJSON.Point).coordinates);
    if (!coords.length) return;
    const lons = coords.map((c) => c[0]), lats = coords.map((c) => c[1]);
    m.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]], { padding: 30, maxZoom: 9, duration: 0 });
  };

  useEffect(() => {
    if (!el.current) return;
    const m = new maplibregl.Map({
      container: el.current,
      style: { version: 8, glyphs: ONLINE_FONTS, sources: {}, layers: [{ id: "bg", type: "background", paint: { "background-color": cssVar("--surface") } }] },
      center: [170, -30], zoom: 1.4, minZoom: 0.5, maxZoom: 13, dragRotate: false, pitchWithRotate: false, renderWorldCopies: true,
      attributionControl: { compact: true, customAttribution: "Borders: Natural Earth" },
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
        m.addLayer({ id: "line", type: "line", source: "countries", paint: { "line-color": cssVar("--surface"), "line-width": 0.45 } });
      }
      m.addSource("area", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      m.addLayer({ id: "area-fill", type: "fill", source: "area", paint: { "fill-color": cssVar("--accent"), "fill-opacity": 0.1 } });
      m.addLayer({ id: "area-line", type: "line", source: "area", paint: { "line-color": cssVar("--accent"), "line-width": 2, "line-dasharray": [3, 2] } });
      m.addSource("rows", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      m.addLayer({ id: "rows", type: "circle", source: "rows", paint: {
        "circle-radius": ["get", "r"], "circle-color": cssVar("--series-1"), "circle-opacity": 0.75,
        "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 1 } });
      m.on("click", "rows", (e) => {
        const f = e.features?.[0];
        if (!f) return;
        new maplibregl.Popup({ closeButton: false }).setLngLat(e.lngLat).setText(String(f.properties?.name ?? "")).addTo(m);
      });
      ready.current = true;
      paint.current();
      if (shapes) addDetail(m, settings.base_map ?? "online").catch(() => {});
    });

    // drawing: press, drag, let go
    let start: maplibregl.LngLat | null = null;
    let points: [number, number][] = [];
    const preview = (a: Area | null) => (m.getSource("area") as GeoJSONSource | undefined)?.setData(
      { type: "FeatureCollection", features: a ? [areaFeature(a)] : [] });
    const shapeOf = (cur: maplibregl.LngLat): Area | null => {
      if (!start) return null;
      const md = modeRef.current;
      if (md === "circle") return { kind: "circle", lon: start.wrap().lng, lat: start.lat, km: Math.max(1, kmBetween([start.lng, start.lat], [cur.lng, cur.lat])) };
      if (md === "box") {
        const w = Math.min(start.lng, cur.lng), e = Math.max(start.lng, cur.lng);
        const wrap = (x: number) => ((((x + 180) % 360) + 360) % 360) - 180;
        return { kind: "box", w: wrap(w), e: wrap(e), s: Math.min(start.lat, cur.lat), n: Math.max(start.lat, cur.lat) };
      }
      if (md === "shape" && points.length >= 3) return { kind: "shape", points: points.map(([x, y]) => [+x.toFixed(4), +y.toFixed(4)]) };
      return null;
    };
    m.on("mousedown", (e) => {
      if (!modeRef.current) return;
      e.preventDefault();
      m.dragPan.disable();
      start = e.lngLat;
      points = [[e.lngLat.lng, e.lngLat.lat]];
    });
    m.on("mousemove", (e) => {
      if (!start || !modeRef.current) return;
      if (modeRef.current === "shape") {
        const last = points[points.length - 1];
        if (Math.abs(last[0] - e.lngLat.lng) + Math.abs(last[1] - e.lngLat.lat) > 0.02 * Math.pow(2, 6 - m.getZoom())) points.push([e.lngLat.lng, e.lngLat.lat]);
        if (points.length > 400) points = points.filter((_, i) => i % 2 === 0);
      }
      preview(shapeOf(e.lngLat));
    });
    m.on("mouseup", (e) => {
      if (!start || !modeRef.current) return;
      const a = shapeOf(e.lngLat);
      start = null;
      m.dragPan.enable();
      setMode("");
      if (a) onAreaRef.current?.(a);
      else paint.current();
    });
    return () => { ready.current = false; m.remove(); map.current = null; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { paint.current(); }, [area, rows, valueKey]);
  useEffect(() => { if (map.current) map.current.getCanvas().style.cursor = mode ? "crosshair" : ""; }, [mode]);

  const useView = () => {
    const m = map.current;
    if (!m) return;
    const b = m.getBounds();
    const wrap = (x: number) => ((((x + 180) % 360) + 360) % 360) - 180;
    const span = b.getEast() - b.getWest();
    onArea?.(span >= 360 ? { kind: "box", w: -180, e: 180, s: Math.max(-90, b.getSouth()), n: Math.min(90, b.getNorth()) }
      : { kind: "box", w: +wrap(b.getWest()).toFixed(3), e: +wrap(b.getEast()).toFixed(3), s: +Math.max(-90, b.getSouth()).toFixed(3), n: +Math.min(90, b.getNorth()).toFixed(3) });
  };

  return (
    <div>
      {draw && (
        <div className="chips-row small" role="toolbar" aria-label="Draw an area">
          {([["circle", "◯ Circle"], ["box", "▭ Box"], ["shape", "✎ Free shape"]] as [Mode, string][]).map(([k, label]) => (
            <button key={k} className={mode === k ? "primary" : ""} aria-pressed={mode === k} onClick={() => setMode(mode === k ? "" : k)}
              title={k === "circle" ? "Press where the middle goes and drag out to the edge" : k === "box" ? "Press at one corner and drag to the other"
                : "Press and draw round the area, then let go"}>{label}</button>
          ))}
          <button onClick={useView} title="The part of the world this map shows now">Use map view</button>
          {area && <button onClick={() => onArea?.(null)}>Clear area</button>}
          <span className="muted">{mode ? "Draw on the map now. Draw again to change it." : "Pick a tool, then draw on the map."}</span>
        </div>
      )}
      <div ref={el} style={{ height, width: "100%", borderRadius: 8, overflow: "hidden", border: "1px solid var(--border)" }}
        aria-label="Map of the query's area and results" />
    </div>
  );
}
