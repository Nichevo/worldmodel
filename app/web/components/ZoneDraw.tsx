"use client";

// Drawing a zone on any MapLibre map: a box (drag), a free shape (click the corners; double-click,
// Enter or a click on the first corner finishes), a circle (drag from the centre), or an outline picked
// from what the map shows (a district, park, lake, port, mine...). A shape being edited shows its
// corners: drag one to move it, click a small dot between two to add one, right-click a corner to drop it.

import type * as maplibregl from "maplibre-gl";
import { useEffect, useRef, useState } from "react";
import { areaKm2, circleRing, kmBetween, type ZoneGeometry, type ZoneKind } from "@/lib/zones";

export type DrawMode = "box" | "shape" | "circle" | "pick" | null;
export type Drawn = { geometry: ZoneGeometry; kind: ZoneKind; circle?: { lon: number; lat: number; km: number }; name?: string; source?: string };

const SRC = "zone-draw";
const LAYERS = ["zone-draw-fill", "zone-draw-halo", "zone-draw-line", "zone-draw-mid", "zone-draw-pts"];
const MAX_HANDLES = 200;
// Bright yellow on a dark edge: stands out on aerial photos and on the plain map alike.
const BLUE = "#ffd43b";
const EDGE = "#1a1a1a";

type F = GeoJSON.Feature<GeoJSON.Geometry, { role: string; i?: number }>;

/** Keeps a ring's longitudes together (a shape drawn across the map's wrap), then within -180..180 where it can be. */
function tidy(ring: number[][]): number[][] {
  const out = ring.map((p) => [p[0], p[1]]);
  for (let i = 1; i < out.length; i++) {
    while (out[i][0] - out[i - 1][0] > 180) out[i][0] -= 360;
    while (out[i][0] - out[i - 1][0] < -180) out[i][0] += 360;
  }
  const mid = (Math.min(...out.map((p) => p[0])) + Math.max(...out.map((p) => p[0]))) / 2;
  const shift = mid > 180 ? -360 : mid < -180 ? 360 : 0;
  return out.map((p) => [Math.round((p[0] + shift) * 1e6) / 1e6, Math.round(p[1] * 1e6) / 1e6]);
}

const closed = (pts: number[][]) => (pts.length && (pts[0][0] !== pts[pts.length - 1][0] || pts[0][1] !== pts[pts.length - 1][1]) ? [...pts, pts[0]] : pts);
const plain = (s: unknown) => String(s ?? "").replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim();

export function useZoneDraw(map: maplibregl.Map | null, mode: DrawMode, setMode: (m: DrawMode) => void, onDrawn: (d: Drawn) => void,
  editing: Drawn | null = null, onEdit?: (d: Drawn) => void) {
  const [hint, setHint] = useState("");
  const pts = useRef<number[][]>([]);
  const cur = useRef<number[] | null>(null);
  const start = useRef<number[] | null>(null);
  const edit = useRef<Drawn | null>(editing);
  edit.current = editing;
  const cbs = useRef({ onDrawn, onEdit, setMode });
  cbs.current = { onDrawn, onEdit, setMode };

  // The drawing's own source and layers, put back if the map's style is changed.
  useEffect(() => {
    if (!map) return;
    const ensure = () => {
      if (!map.getStyle()?.layers) return;
      if (!map.getSource(SRC)) map.addSource(SRC, { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      if (!map.getLayer("zone-draw-fill")) map.addLayer({ id: "zone-draw-fill", type: "fill", source: SRC, filter: ["==", ["get", "role"], "shape"], paint: { "fill-color": BLUE, "fill-opacity": 0.18 } });
      if (!map.getLayer("zone-draw-halo")) map.addLayer({ id: "zone-draw-halo", type: "line", source: SRC, filter: ["in", ["get", "role"], ["literal", ["shape", "line"]]], paint: { "line-color": EDGE, "line-width": 6, "line-opacity": 0.7 } });
      if (!map.getLayer("zone-draw-line")) map.addLayer({ id: "zone-draw-line", type: "line", source: SRC, filter: ["in", ["get", "role"], ["literal", ["shape", "line"]]], paint: { "line-color": BLUE, "line-width": 3 } });
      if (!map.getLayer("zone-draw-mid")) map.addLayer({ id: "zone-draw-mid", type: "circle", source: SRC, filter: ["==", ["get", "role"], "mid"], paint: { "circle-radius": 4, "circle-color": "#fff", "circle-stroke-color": EDGE, "circle-stroke-width": 1.5, "circle-opacity": 0.9 } });
      if (!map.getLayer("zone-draw-pts")) map.addLayer({ id: "zone-draw-pts", type: "circle", source: SRC, filter: ["==", ["get", "role"], "vertex"], paint: { "circle-radius": 6, "circle-color": BLUE, "circle-stroke-color": EDGE, "circle-stroke-width": 2.5 } });
      // Keep the drawing on top: the map's own layers (a background picture, outlines) can be added after it.
      const ids = (map.getStyle().layers ?? []).map((l) => l.id);
      if (ids.slice(-LAYERS.length).join() !== LAYERS.join()) for (const l of LAYERS) if (map.getLayer(l)) map.moveLayer(l);
      draw();
    };
    const safe = () => { try { ensure(); } catch { /* the style is between changes: the next styledata puts it back */ } };
    safe();
    map.on("styledata", safe);
    return () => {
      map.off("styledata", safe);
      try { for (const l of LAYERS) if (map.getLayer(l)) map.removeLayer(l); if (map.getSource(SRC)) map.removeSource(SRC); } catch { /* the map is gone */ }
    };
  }, [map]); // eslint-disable-line react-hooks/exhaustive-deps

  function features(): F[] {
    const out: F[] = [];
    const ring = (r: number[][]) => ({ type: "Polygon" as const, coordinates: [closed(r)] });
    if (mode === "shape" && pts.current.length) {
      const p = cur.current ? [...pts.current, cur.current] : pts.current;
      if (p.length >= 3) out.push({ type: "Feature", geometry: ring(p), properties: { role: "shape" } });
      else out.push({ type: "Feature", geometry: { type: "LineString", coordinates: p }, properties: { role: "line" } });
      pts.current.forEach((q, i) => out.push({ type: "Feature", geometry: { type: "Point", coordinates: q }, properties: { role: "vertex", i } }));
    } else if (mode === "box" && start.current && cur.current) {
      const [a, b] = [start.current, cur.current];
      out.push({ type: "Feature", geometry: ring([[a[0], a[1]], [b[0], a[1]], [b[0], b[1]], [a[0], b[1]]]), properties: { role: "shape" } });
    } else if (mode === "circle" && start.current && cur.current) {
      out.push({ type: "Feature", geometry: ring(circleRing(start.current[0], start.current[1], kmBetween(start.current, cur.current))), properties: { role: "shape" } });
    } else if (edit.current) {
      const g = edit.current.geometry;
      out.push({ type: "Feature", geometry: g, properties: { role: "shape" } });
      if (g.type === "Polygon" && edit.current.kind !== "circle" && g.coordinates[0].length - 1 <= MAX_HANDLES) {
        const r = g.coordinates[0].slice(0, -1);
        r.forEach((q, i) => {
          out.push({ type: "Feature", geometry: { type: "Point", coordinates: q }, properties: { role: "vertex", i } });
          const n = r[(i + 1) % r.length];
          out.push({ type: "Feature", geometry: { type: "Point", coordinates: [(q[0] + n[0]) / 2, (q[1] + n[1]) / 2] }, properties: { role: "mid", i } });
        });
      }
    }
    return out;
  }

  function draw() {
    const src = map?.getSource(SRC) as maplibregl.GeoJSONSource | undefined;
    src?.setData({ type: "FeatureCollection", features: features() });
  }

  // Redraw when what is shown changes.
  useEffect(() => { draw(); }, [editing, mode]); // eslint-disable-line react-hooks/exhaustive-deps

  // Drawing a new zone.
  useEffect(() => {
    if (!map || !mode) { setHint(""); return; }
    pts.current = []; cur.current = null; start.current = null;
    const canvas = map.getCanvas();
    canvas.style.cursor = "crosshair";
    const dz = map.doubleClickZoom.isEnabled();
    map.doubleClickZoom.disable();
    const ll = (e: maplibregl.MapMouseEvent) => [e.lngLat.lng, e.lngLat.lat];
    const finish = (d: Drawn | null) => {
      pts.current = []; cur.current = null; start.current = null;
      map.dragPan.enable();
      cbs.current.setMode(null);
      draw();
      if (d) cbs.current.onDrawn(d);
    };
    const finishShape = () => {
      // a double-click adds the same corner twice: drop corners within a few pixels of the one before
      const keep: number[][] = [];
      for (const p of pts.current) {
        const last = keep[keep.length - 1];
        if (last) {
          const a = map.project(last as [number, number]), b = map.project(p as [number, number]);
          if (Math.hypot(a.x - b.x, a.y - b.y) < 5) continue;
        }
        keep.push(p);
      }
      if (keep.length < 3) { setHint("A shape needs three corners or more."); return; }
      finish({ geometry: { type: "Polygon", coordinates: [closed(tidy(keep))] }, kind: "shape" });
    };
    const hints: Record<string, string> = {
      box: "Drag a box on the map. Esc stops.", shape: "Click each corner. Double-click, Enter or a click on the first corner finishes; Backspace takes the last corner back; Esc stops.",
      circle: "Press at the centre and drag out to the edge. Esc stops.", pick: "Click a district, park, lake, port, mine or anything with an outline on the map. Esc stops.",
    };
    setHint(hints[mode]);
    const down = (e: maplibregl.MapMouseEvent) => {
      if (e.originalEvent.button !== 0 || (mode !== "box" && mode !== "circle")) return;
      e.preventDefault();
      map.dragPan.disable();
      start.current = ll(e); cur.current = ll(e);
    };
    const move = (e: maplibregl.MapMouseEvent) => {
      if ((mode === "box" || mode === "circle") && !start.current) return;
      cur.current = ll(e);
      if (mode === "circle" && start.current) setHint(`Radius ${kmBetween(start.current, cur.current).toFixed(2)} km: let go to finish.`);
      if (mode === "box" && start.current) {
        const ring = [[start.current[0], start.current[1]], [cur.current[0], start.current[1]], [cur.current[0], cur.current[1]], [start.current[0], cur.current[1]]];
        setHint(`${areaKm2(ring).toFixed(1)} km²: let go to finish.`);
      }
      if (mode === "shape" && pts.current.length >= 2) setHint(`${pts.current.length} corners · ${areaKm2([...pts.current, cur.current]).toFixed(1)} km² · double-click or Enter finishes.`);
      draw();
    };
    const up = () => {
      if (!start.current || !cur.current) return;
      const a = start.current, b = cur.current;
      if (mode === "box") {
        const pa = map.project(a as [number, number]), pb = map.project(b as [number, number]);
        if (Math.abs(pa.x - pb.x) < 4 || Math.abs(pa.y - pb.y) < 4) { start.current = null; map.dragPan.enable(); return; }
        const ring = tidy([[Math.min(a[0], b[0]), Math.min(a[1], b[1])], [Math.max(a[0], b[0]), Math.min(a[1], b[1])], [Math.max(a[0], b[0]), Math.max(a[1], b[1])], [Math.min(a[0], b[0]), Math.max(a[1], b[1])]]);
        finish({ geometry: { type: "Polygon", coordinates: [closed(ring)] }, kind: "box" });
      } else if (mode === "circle") {
        const km = kmBetween(a, b);
        if (km < 0.05) { start.current = null; map.dragPan.enable(); return; }
        const c = tidy([a])[0];
        finish({ geometry: { type: "Polygon", coordinates: [tidy(circleRing(c[0], c[1], km))] }, kind: "circle", circle: { lon: c[0], lat: c[1], km: Math.round(km * 1000) / 1000 } });
      }
    };
    const click = (e: maplibregl.MapMouseEvent) => {
      if (mode === "shape") {
        const p = ll(e);
        if (pts.current.length >= 3) {
          const a = map.project(pts.current[0] as [number, number]);
          if (Math.hypot(a.x - e.point.x, a.y - e.point.y) < 10) { finishShape(); return; }
        }
        pts.current = [...pts.current, p];
        draw();
      } else if (mode === "pick") {
        const got = map.queryRenderedFeatures(e.point).filter((f) => (f.geometry.type === "Polygon" || f.geometry.type === "MultiPolygon") && !f.layer.id.startsWith("zone-draw"));
        // the countries' own fill and your other zones go last, so a lake, city or mine outline wins over the country around it
        const rank = (id: string) => (id === "fill" || id.startsWith("look-") ? 2 : id.startsWith("ov-areas") ? 1 : 0);
        got.sort((a, b) => rank(a.layer.id) - rank(b.layer.id));
        if (!got.length) { setHint("Nothing with an outline there. Try zooming in, or turn on a layer with outlines (districts, parks, mines)."); return; }
        const f = got[0];
        let pieces: GeoJSON.Feature[] = [f];
        if (f.id != null && f.source) { // a tiled outline comes in pieces, one per map tile: gather every piece of it in view
          try {
            const same = map.querySourceFeatures(f.source, { sourceLayer: f.sourceLayer, filter: ["==", ["id"], f.id] });
            if (same.length) pieces = same;
          } catch { /* keep the one */ }
        }
        const polys: number[][][][] = [];
        const seen = new Set<string>();
        for (const p of pieces) {
          const g = p.geometry as GeoJSON.Polygon | GeoJSON.MultiPolygon;
          for (const poly of g.type === "Polygon" ? [g.coordinates] : g.coordinates) {
            const k = JSON.stringify(poly[0].slice(0, 3));
            if (seen.has(k)) continue;
            seen.add(k);
            polys.push([closed(tidy(poly[0]))]);
          }
        }
        const props = (f.properties ?? {}) as Record<string, unknown>;
        const name = plain(props.name_en ?? props.name ?? props.NAME ?? props.title ?? props.label ?? "").slice(0, 60);
        finish({ geometry: polys.length === 1 ? { type: "Polygon", coordinates: polys[0] } : { type: "MultiPolygon", coordinates: polys.slice(0, 50) },
          kind: "outline", name, source: `${f.layer.id}${name ? `: ${name}` : ""}` });
      }
    };
    const dbl = (e: maplibregl.MapMouseEvent) => { if (mode === "shape") { e.preventDefault(); finishShape(); } };
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") finish(null);
      else if (mode === "shape" && e.key === "Enter") finishShape();
      else if (mode === "shape" && e.key === "Backspace" && !(e.target instanceof HTMLInputElement)) { pts.current = pts.current.slice(0, -1); draw(); }
    };
    map.on("mousedown", down); map.on("mousemove", move); map.on("mouseup", up); map.on("click", click); map.on("dblclick", dbl);
    window.addEventListener("keydown", key);
    return () => {
      map.off("mousedown", down); map.off("mousemove", move); map.off("mouseup", up); map.off("click", click); map.off("dblclick", dbl);
      window.removeEventListener("keydown", key);
      canvas.style.cursor = "";
      map.dragPan.enable();
      if (dz) map.doubleClickZoom.enable();
    };
  }, [map, mode]); // eslint-disable-line react-hooks/exhaustive-deps

  // Editing a shape's corners.
  useEffect(() => {
    if (!map || mode || !editing || editing.kind === "circle" || editing.geometry.type !== "Polygon") return;
    let drag: number | null = null;
    const ring = () => (edit.current?.geometry.coordinates[0] as number[][]).slice(0, -1);
    const put = (r: number[][], done: boolean) => {
      const d: Drawn = { ...edit.current!, kind: edit.current!.kind === "box" ? "shape" : edit.current!.kind, geometry: { type: "Polygon", coordinates: [closed(tidy(r))] } };
      edit.current = d;
      draw();
      if (done) cbs.current.onEdit?.(d);
    };
    const enter = () => { map.getCanvas().style.cursor = "move"; };
    const leave = () => { if (drag == null) map.getCanvas().style.cursor = ""; };
    const down = (e: maplibregl.MapLayerMouseEvent) => {
      const i = e.features?.[0]?.properties?.i;
      if (i == null) return;
      e.preventDefault();
      drag = Number(i);
      map.dragPan.disable();
    };
    const move = (e: maplibregl.MapMouseEvent) => {
      if (drag == null) return;
      const r = ring();
      r[drag] = [e.lngLat.lng, e.lngLat.lat];
      put(r, false);
    };
    const up = () => {
      if (drag == null) return;
      drag = null;
      map.dragPan.enable();
      put(ring(), true);
    };
    const addMid = (e: maplibregl.MapLayerMouseEvent) => {
      const i = e.features?.[0]?.properties?.i;
      if (i == null) return;
      const r = ring();
      r.splice(Number(i) + 1, 0, [e.lngLat.lng, e.lngLat.lat]);
      put(r, true);
    };
    const dropOne = (e: maplibregl.MapLayerMouseEvent) => {
      const i = e.features?.[0]?.properties?.i;
      const r = ring();
      if (i == null || r.length <= 3) return;
      e.preventDefault();
      r.splice(Number(i), 1);
      put(r, true);
    };
    map.on("mouseenter", "zone-draw-pts", enter); map.on("mouseleave", "zone-draw-pts", leave);
    map.on("mousedown", "zone-draw-pts", down); map.on("mousemove", move); map.on("mouseup", up);
    map.on("click", "zone-draw-mid", addMid); map.on("contextmenu", "zone-draw-pts", dropOne);
    return () => {
      map.off("mouseenter", "zone-draw-pts", enter); map.off("mouseleave", "zone-draw-pts", leave);
      map.off("mousedown", "zone-draw-pts", down); map.off("mousemove", move); map.off("mouseup", up);
      map.off("click", "zone-draw-mid", addMid); map.off("contextmenu", "zone-draw-pts", dropOne);
      map.dragPan.enable();
    };
  }, [map, mode, editing?.kind, editing?.geometry.type, editing != null]); // eslint-disable-line react-hooks/exhaustive-deps

  return { hint };
}
