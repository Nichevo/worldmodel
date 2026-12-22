// Measure distance and height on any map: click places (or city dots) to lay out a route; each leg is
// drawn along the great circle (the shortest path over the globe), with a label along it
// giving the distance and the bearing each way, like a flight plan. Points can be dragged.
// A path can also be drawn freehand, picked from a line on the map or loaded from a file, and the
// Height button opens the height card (lib/profile.ts) for it.
import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource } from "maplibre-gl";
import { cssVar } from "@/lib/colors";

import { R_KM, bearing, distanceKm, greatCircle } from "@/lib/distance";
import { get, send } from "@/lib/api";
import { type LL, readPathFile, unwrap } from "@/lib/elevation";
import { ProfileCard } from "@/lib/profile";

export { bearing, distanceKm, greatCircle };
const deg = (r: number) => (r * 180) / Math.PI;

export type Units = "km" | "nm" | "mi";
export const UNIT_LABEL: Record<Units, string> = { km: "km", nm: "NM", mi: "mi" };
const PER_KM: Record<Units, number> = { km: 1, nm: 1 / 1.852, mi: 1 / 1.609344 };
export const CRUISE_KMH = 850; // a jet airliner's usual cruising speed, for a rough flight time

export function fmtDistance(km: number, units: Units): string {
  const v = km * PER_KM[units];
  return `${v >= 100 ? Math.round(v).toLocaleString() : v.toFixed(1)} ${UNIT_LABEL[units]}`;
}

export function flightTime(km: number): string {
  const h = km / CRUISE_KMH + 0.5; // half an hour for take-off, climb and landing
  return `${Math.floor(h)} h ${String(Math.round((h % 1) * 60)).padStart(2, "0")} min`;
}

// A leg's label text, arrows pointing along the line as it sits on screen: the bearing
// to travel left, then the distance, then the bearing to travel right.
export function legText(a: [number, number], b: [number, number], units: Units, aOnLeft: boolean): string {
  const fwd = Math.round(bearing(a, b)) % 360, back = Math.round(bearing(b, a)) % 360;
  const d = fmtDistance(distanceKm(a, b), units);
  const [left, right] = aOnLeft ? [back, fwd] : [fwd, back];
  return `← ${String(left).padStart(3, "0")}° · ${d} · ${String(right).padStart(3, "0")}° →`;
}

type Point = { lng: number; lat: number; name?: string };
type Mode = "click" | "free" | "pick" | "cut";
type Saved = { id: string; name: string; how: string; line: LL[]; km: number };

// Lines on the map that can be picked as a path (rivers, railways, roads, ferries, cables,
// pipelines, borders...): any line drawn by a map layer, not the ruler's own.
const OWN = new Set(["measure-line", "measure-casing", "profile-section"]);

export type MeasureOptions = {
  reliefTiles: () => string;   // the height tiles' address, for the Height card
};

// The tool on one map. `cityAt` finds a city dot under the pointer, so a click on one snaps to it.
// Paths are clicked points (great-circle legs), a freehand line, a line picked from the map (whole,
// or the part between two clicks) or a GPX, KML or GeoJSON file; the Height button opens the
// height card for whichever it is.
export class MeasureTool {
  on = false;
  private points: Point[] = [];
  private line: LL[] | null = null;    // freehand, picked or loaded: the path as it is
  private lineName = "";
  private how: "click" | "free" | "pick" | "file" = "click";
  private mode: Mode = "click";
  private cut: LL[] = [];
  private drawing: LL[] | null = null;
  private units: Units = "km";
  private markers: maplibregl.Marker[] = [];
  private labels: maplibregl.Marker[] = [];
  private panel: HTMLDivElement;
  private button: HTMLButtonElement;
  private card: ProfileCard;
  private saved: Saved[] | null = null;
  private msg = "";
  private refresh: ReturnType<typeof setTimeout> | undefined;
  private quietUntil = 0;  // the click that ends a freehand line is not a new point

  constructor(private m: maplibregl.Map, private cityAt: (p: maplibregl.Point) => { lng: number; lat: number; name: string } | null,
              opts?: MeasureOptions) {
    const box = document.createElement("div");
    box.className = "maplibregl-ctrl maplibregl-ctrl-group";
    this.button = document.createElement("button");
    this.button.type = "button";
    this.button.className = "measure-btn";
    this.button.title = "Measure distance and height: click places on the map, draw a line or pick one (Esc to stop)";
    this.button.setAttribute("aria-label", "Measure distance");
    this.button.setAttribute("aria-pressed", "false");
    this.button.innerHTML = '<svg viewBox="0 0 20 20" width="18" height="18" aria-hidden="true"><path d="M3 14 L14 3 L17 6 L6 17 Z" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M6 11 l1.5 1.5 M8.5 8.5 l1.5 1.5 M11 6 l1.5 1.5" stroke="currentColor" stroke-width="1.4"/></svg>';
    this.button.onclick = () => this.toggle();
    box.appendChild(this.button);
    m.addControl({ onAdd: () => box, onRemove: () => box.remove() }, "top-right");
    this.panel = document.createElement("div");
    this.panel.className = "measure-panel";
    this.panel.hidden = true;
    m.getContainer().appendChild(this.panel);
    const relief = opts?.reliefTiles ?? (() => `${location.origin}/api/v1/tiles/relief/{z}/{x}/{y}`);
    this.card = new ProfileCard(m, {
      reliefTiles: relief,
      onClose: () => this.panelHtml(),
      units: () => this.units,
      name: () => this.lineName || this.defaultName(),
      onSave: async (name) => {
        const line = this.route();
        await send("POST", "/elevation/paths", { name, line: line.map(([x, y]) => [+x.toFixed(6), +y.toFixed(6)]), how: this.how });
        this.lineName = name;
        this.saved = null;
        this.panelHtml();
      },
    });
    m.on("click", (e) => {
      if (!this.on || Date.now() < this.quietUntil) return;
      if (this.mode === "free") return;
      if (this.mode === "pick") { void this.pickAt(e.point); return; }
      if (this.mode === "cut" && this.line) {
        this.cut.push([e.lngLat.lng, e.lngLat.lat]);
        if (this.cut.length === 2) this.cutLine();
        this.draw();
        return;
      }
      if (this.line) { this.line = null; this.lineName = ""; }  // a click after a line starts a new clicked route
      this.how = "click";
      const city = this.cityAt(e.point);
      this.points.push(city ?? { lng: e.lngLat.lng, lat: e.lngLat.lat });
      this.draw();
    });
    // Freehand: hold and drag (the map stays still while drawing).
    const start = (e: maplibregl.MapMouseEvent | maplibregl.MapTouchEvent) => {
      if (!this.on || this.mode !== "free") return;
      e.preventDefault();
      this.drawing = [[e.lngLat.lng, e.lngLat.lat]];
      this.points = [];
      this.line = null;
    };
    const move = (e: maplibregl.MapMouseEvent | maplibregl.MapTouchEvent) => {
      if (!this.drawing) return;
      const last = this.drawing[this.drawing.length - 1];
      const p = this.m.project(last as [number, number]);
      if (Math.hypot(p.x - e.point.x, p.y - e.point.y) < 3) return;
      this.drawing.push([e.lngLat.lng, e.lngLat.lat]);
      this.drawLine(unwrap(this.drawing));
    };
    const end = () => {
      if (!this.drawing) return;
      const got = unwrap(this.drawing);
      this.drawing = null;
      this.quietUntil = Date.now() + 400;
      if (got.length >= 2) {
        this.line = got;
        this.lineName = "";
        this.how = "free";
        this.mode = "click";
        this.m.dragPan.enable();
        this.draw();
        void this.card.show(this.route());
      }
    };
    m.on("mousedown", start);
    m.on("touchstart", start);
    m.on("mousemove", move);
    m.on("touchmove", move);
    m.on("mouseup", end);
    m.on("touchend", end);
    // A new map style (a different background, or the plain map when the map detail did not
    // answer) drops the ruler's line: put it back.
    m.on("styledata", () => {
      if (this.on && !this.m.getSource("measure") && this.route().length >= 2) this.draw();
    });
    m.getContainer().addEventListener("keydown", (e) => {
      if (!this.on) return;
      if ((e.target as HTMLElement)?.tagName === "INPUT") return;
      if (e.key === "Escape") this.toggle(false);
      if (e.key === "Backspace") { this.undo(); }
    });
  }

  toggle(on = !this.on) {
    this.on = on;
    this.button.classList.toggle("on", on);
    this.button.setAttribute("aria-pressed", String(on));
    this.m.getCanvas().style.cursor = on ? "crosshair" : "";
    if (on) this.m.getContainer().focus();
    if (!on) {
      this.points = [];
      this.line = null;
      this.lineName = "";
      this.setMode("click");
      this.card.close();
    }
    this.draw();
  }

  private setMode(mode: Mode) {
    this.mode = mode;
    this.msg = "";
    if (mode === "free") this.m.dragPan.disable(); else this.m.dragPan.enable();
    if (mode !== "cut") this.cut = [];
    this.m.getCanvas().style.cursor = !this.on ? "" : mode === "pick" ? "pointer" : "crosshair";
    this.panelHtml();
  }

  private undo() {
    if (this.line) { this.line = null; this.lineName = ""; } else this.points.pop();
    this.draw();
  }

  private defaultName() {
    const pts = this.points;
    if (pts.length >= 2 && (pts[0].name || pts[pts.length - 1].name)) return `${pts[0].name || "Start"} to ${pts[pts.length - 1].name || "end"}`;
    return "Path";
  }

  // The path as one line of [lng, lat]: the clicked legs along great circles, or the line as drawn.
  route(): LL[] {
    if (this.line) return this.line;
    const out: LL[] = [];
    for (let i = 1; i < this.points.length; i++) {
      const prevEnd = out.length ? out[out.length - 1] : [this.points[0].lng, this.points[0].lat] as LL;
      const a: LL = [this.points[i - 1].lng, this.points[i - 1].lat], b: LL = [this.points[i].lng, this.points[i].lat];
      const leg = greatCircle(a, b);
      const shift = Math.round((prevEnd[0] - leg[0][0]) / 360) * 360;
      out.push(...leg.slice(out.length ? 1 : 0).map(([x, y]) => [x + shift, y] as LL));
    }
    return out;
  }

  private lineKm(line: LL[]) {
    let t = 0;
    for (let i = 1; i < line.length; i++) t += distanceKm(line[i - 1], line[i]);
    return t;
  }

  // A line drawn by one of the map's layers under the pointer: its whole stored line when the
  // layer comes from the app's server (the map's own copy is cut at tile edges), else as drawn.
  private async pickAt(pt: maplibregl.Point) {
    const feats = this.m.queryRenderedFeatures([[pt.x - 6, pt.y - 6], [pt.x + 6, pt.y + 6]])
      .filter((f) => !OWN.has(f.layer.id) && (f.geometry.type === "LineString" || f.geometry.type === "MultiLineString"));
    const f = feats[0];
    if (!f) { this.msg = "No line there: click right on a river, railway, road, ferry route, cable or border."; this.panelHtml(); return; }
    const at = this.m.unproject(pt);
    let parts: LL[][] = f.geometry.type === "LineString" ? [f.geometry.coordinates as LL[]] : (f.geometry as GeoJSON.MultiLineString).coordinates as LL[][];
    const props = f.properties ?? {};
    const name = String(props.name ?? props.NAME ?? props.name_en ?? "") || "Line";
    if (typeof props.layer === "string" && props.id !== undefined) {
      try {
        const whole = await get<{ name: string; lines: LL[][] }>(`/elevation/line/${encodeURIComponent(props.layer)}/${encodeURIComponent(String(props.id))}`);
        if (whole.lines.length) parts = whole.lines;
      } catch { /* the map's copy */ }
    }
    // The part nearest the click, then any parts that join on to it end to end.
    const d2 = (p: LL) => (p[0] - at.lng) ** 2 + (p[1] - at.lat) ** 2;
    parts.sort((a, b) => Math.min(...a.map(d2)) - Math.min(...b.map(d2)));
    let line = [...parts[0]];
    const rest = parts.slice(1);
    for (let grew = true; grew && rest.length;) {
      grew = false;
      for (let i = 0; i < rest.length; i++) {
        const r = rest[i], head = line[0], tail = line[line.length - 1];
        const near = (a: LL, b: LL) => distanceKm(a, b) < 0.05;
        if (near(tail, r[0])) line = [...line, ...r.slice(1)];
        else if (near(tail, r[r.length - 1])) line = [...line, ...r.slice(0, -1).reverse()];
        else if (near(head, r[r.length - 1])) line = [...r.slice(0, -1), ...line];
        else if (near(head, r[0])) line = [...r.slice(1).reverse(), ...line];
        else continue;
        rest.splice(i, 1);
        grew = true;
        break;
      }
    }
    this.points = [];
    this.line = unwrap(line);
    this.lineName = name;
    this.how = "pick";
    this.mode = "click";
    this.m.getCanvas().style.cursor = "crosshair";
    this.msg = `Picked ${name}. "Use part" keeps only the stretch between two clicks.`;
    this.draw();
    void this.card.show(this.route());
  }

  // Keeps the part of the line between the two clicked places (nearest points on it).
  private cutLine() {
    if (!this.line || this.cut.length < 2) return;
    const near = (p: LL) => {
      let best = 0, bd = Infinity;
      this.line!.forEach((q, i) => { const d = distanceKm(p, q); if (d < bd) { bd = d; best = i; } });
      return best;
    };
    const [a, b] = [near(this.cut[0]), near(this.cut[1])].sort((x, y) => x - y);
    if (b - a >= 1) this.line = this.line.slice(a, b + 1);
    this.cut = [];
    this.mode = "click";
    this.msg = "";
    if (this.card.open) void this.card.show(this.route());
  }

  private loadFile(file: File) {
    void file.text().then((t) => {
      const got = readPathFile(t, file.name);
      if (!got) { this.msg = `${file.name}: no line found (GPX track or route, KML line or GeoJSON line).`; this.panelHtml(); return; }
      this.points = [];
      this.line = got.line;
      this.lineName = got.name;
      this.how = "file";
      this.draw();
      void this.card.show(this.route());
      this.fit(got.line);
    });
  }

  private fit(line: LL[]) {
    const xs = line.map((p) => p[0]), ys = line.map((p) => p[1]);
    // Room left for the panel (top left) and the height card (along the bottom).
    const h = this.m.getContainer().clientHeight, w = this.m.getContainer().clientWidth;
    const bottom = (this.card.cardHeight || (h > 560 ? Math.min(h * 0.5, 400) : 0)) + 40, left = w > 800 ? 340 : 30;
    this.m.fitBounds([[Math.min(...xs), Math.min(...ys)], [Math.max(...xs), Math.max(...ys)]],
      { padding: { top: 40, left, right: 60, bottom }, maxZoom: 14, duration: 600 });
  }

  private ensureLayers() {
    if (this.m.getSource("measure")) return;
    this.m.addSource("measure", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
    this.m.addLayer({ id: "measure-casing", type: "line", source: "measure", layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": cssVar("--surface"), "line-width": 6, "line-opacity": 0.9 } });
    this.m.addLayer({ id: "measure-line", type: "line", source: "measure", layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": cssVar("--ink"), "line-width": 2.8 } });
  }

  private drawLine(line: LL[]) {
    if (!this.m.getSource("measure")) this.ensureLayers();
    (this.m.getSource("measure") as GeoJSONSource).setData({ type: "FeatureCollection",
      features: line.length > 1 ? [{ type: "Feature", geometry: { type: "LineString", coordinates: line }, properties: {} }] : [] });
  }

  private draw() {
    if (!this.m.isStyleLoaded() && !this.m.getSource("measure")) { this.m.once("idle", () => this.draw()); return; }
    this.ensureLayers();
    this.markers.forEach((mk) => mk.remove());
    this.labels.forEach((mk) => mk.remove());
    this.markers = [];
    this.labels = [];
    if (this.line) {
      this.drawLine(this.line);
      const ends = [this.line[0], this.line[this.line.length - 1], ...this.cut];
      this.markers = ends.map((p) => {
        const el = document.createElement("div");
        el.className = "measure-pt";
        return new maplibregl.Marker({ element: el }).setLngLat(p as [number, number]).addTo(this.m);
      });
      this.panelHtml();
      this.later();
      return;
    }
    const pts = this.points;
    const legs: [number, number][][] = [];
    for (let i = 1; i < pts.length; i++) {
      // Each leg starts where the last ended, longitude kept continuous across the date line.
      const prevEnd = legs.length ? legs[legs.length - 1][legs[legs.length - 1].length - 1] : [pts[0].lng, pts[0].lat] as [number, number];
      const a: [number, number] = [pts[i - 1].lng, pts[i - 1].lat], b: [number, number] = [pts[i].lng, pts[i].lat];
      const line = greatCircle(a, b);
      const shift = Math.round((prevEnd[0] - line[0][0]) / 360) * 360;
      legs.push(line.map(([x, y]) => [x + shift, y]));
    }
    (this.m.getSource("measure") as GeoJSONSource).setData({ type: "FeatureCollection",
      features: legs.map((c) => ({ type: "Feature", geometry: { type: "LineString", coordinates: c }, properties: {} })) });
    this.markers = pts.map((p, i) => {
      const el = document.createElement("div");
      el.className = "measure-pt";
      el.title = p.name ?? "Drag to move";
      const mk = new maplibregl.Marker({ element: el, draggable: true }).setLngLat([p.lng, p.lat]).addTo(this.m);
      mk.on("dragend", () => { const ll = mk.getLngLat(); this.points[i] = { lng: ll.lng, lat: ll.lat }; this.draw(); });
      return mk;
    });
    this.labels = legs.map((line, i) => this.label(line, [pts[i].lng, pts[i].lat], [pts[i + 1].lng, pts[i + 1].lat]));
    this.panelHtml();
    this.later();
  }

  // The height card follows the path as it changes (after a short pause, so dragging stays quick).
  private later() {
    if (!this.card.open) return;
    clearTimeout(this.refresh);
    this.refresh = setTimeout(() => { if (this.card.open) void this.card.show(this.route()); }, 400);
  }

  // The label along a leg, at its middle, turned to follow the line and kept upright.
  private label(line: [number, number][], a: [number, number], b: [number, number]) {
    const mid = Math.floor(line.length / 2);
    const p1 = this.m.project(line[Math.max(0, mid - 2)] as [number, number]);
    const p2 = this.m.project(line[Math.min(line.length - 1, mid + 2)] as [number, number]);
    let angle = deg(Math.atan2(p2.y - p1.y, p2.x - p1.x));
    const aOnLeft = angle > -90 && angle < 90;
    if (!aOnLeft) angle += 180;
    const el = document.createElement("div");
    el.className = "measure-label";
    el.textContent = legText(a, b, this.units, aOnLeft);
    return new maplibregl.Marker({ element: el, rotation: angle, rotationAlignment: "map", offset: [0, -16] })
      .setLngLat(line[mid] as [number, number]).addTo(this.m);
  }

  private panelHtml() {
    const pts = this.points;
    this.panel.hidden = !this.on;
    if (!this.on) return;
    const unitBtns = (["km", "nm", "mi"] as Units[]).map((u) =>
      `<button type="button" data-u="${u}" class="${u === this.units ? "on" : ""}">${UNIT_LABEL[u]}</button>`).join("");
    const modes: [Mode | "file", string, string][] = [["click", "Click", "Click places (or city dots) for straight legs"],
      ["free", "Draw", "Hold and drag to draw the path freehand"], ["pick", "Pick a line", "Click a river, railway, road, ferry route, cable or border to use it"],
      ["file", "Load file", "A GPX track or route, a KML line or a GeoJSON line"]];
    const modeBtns = modes.map(([k, t, tip]) => `<button type="button" data-m="${k}" title="${esc(tip)}" class="${this.mode === k ? "on" : ""}" aria-pressed="${this.mode === k}">${t}</button>`).join("");
    let body = "";
    if (this.line) {
      const km = this.lineKm(this.line);
      body = `<p><b>${esc(this.lineName || (this.how === "free" ? "Drawn path" : "Path"))}</b>: <b>${fmtDistance(km, this.units)}</b></p>`
        + (this.mode === "cut" ? `<p>Click ${this.cut.length ? "the other end" : "where the part starts and then where it ends"}.</p>` : "");
    } else if (pts.length < 2) {
      body = this.mode === "free" ? `<p>Hold the mouse button and drag along the way you want; let go to finish.</p>`
        : this.mode === "pick" ? `<p>Click a line on the map: a river, railway, road, ferry route, cable, pipeline or border.</p>`
        : `<p>Click two or more places, or city dots. Drag a point to move it; Backspace removes the last one.</p>`;
    } else {
      let total = 0;
      const rows: string[] = [];
      for (let i = 1; i < pts.length; i++) {
        const km = distanceKm([pts[i - 1].lng, pts[i - 1].lat], [pts[i].lng, pts[i].lat]);
        total += km;
        const name = (p: Point, n: number) => p.name ?? `Point ${n + 1}`;
        rows.push(`<li>${esc(name(pts[i - 1], i - 1))} to ${esc(name(pts[i], i))}: <b>${fmtDistance(km, this.units)}</b></li>`);
      }
      body = `<ol>${rows.join("")}</ol>${pts.length > 2 ? `<p>Total <b>${fmtDistance(total, this.units)}</b></p>` : ""}`
        + `<p class="muted">By air about ${flightTime(total)} at ${CRUISE_KMH} km/h. Bearings are from true north.</p>`;
    }
    const has = this.route().length >= 2;
    const savedList = this.saved === null ? `<button type="button" data-a="list">Saved paths…</button>`
      : this.saved.length ? `<select data-a="saved" aria-label="Saved paths"><option value="">Saved paths (${this.saved.length})</option>${this.saved.map((p) => `<option value="${esc(p.id)}">${esc(p.name)} · ${fmtDistance(p.km, this.units)}</option>`).join("")}</select><button type="button" data-a="del" title="Delete the saved path picked in the list">Delete</button>`
        : `<span class="muted">No saved paths yet</span>`;
    this.panel.innerHTML = `<div class="measure-head"><b>Measure distance and height</b><span class="measure-units">${unitBtns}</span></div>`
      + `<div class="measure-modes">${modeBtns}<input type="file" accept=".gpx,.kml,.geojson,.json,application/gpx+xml,application/vnd.google-earth.kml+xml,application/geo+json" hidden></div>`
      + body + (this.msg ? `<p class="muted">${esc(this.msg)}</p>` : "")
      + `<div class="measure-actions">${has ? `<button type="button" data-a="height" class="${this.card.open ? "on" : ""}" title="Ground height along the path, with named peaks and passes">Height</button>` : ""}`
      + `${this.line && this.how === "pick" ? `<button type="button" data-a="cut" title="Keep only the part between two clicks">Use part</button>` : ""}`
      + `<button type="button" data-a="undo">Undo</button><button type="button" data-a="clear">Clear</button><button type="button" data-a="done">Done</button></div>`
      + `<div class="measure-actions">${savedList}</div>`;
    this.panel.querySelectorAll<HTMLButtonElement>("button[data-u]").forEach((b) => {
      b.onclick = () => { this.units = b.dataset.u as Units; this.draw(); };
    });
    const input = this.panel.querySelector<HTMLInputElement>("input[type=file]")!;
    input.onchange = () => { const f = input.files?.[0]; if (f) this.loadFile(f); };
    this.panel.querySelectorAll<HTMLButtonElement>("button[data-m]").forEach((b) => {
      b.onclick = () => { if (b.dataset.m === "file") input.click(); else this.setMode(b.dataset.m as Mode); };
    });
    const sel = this.panel.querySelector<HTMLSelectElement>("select[data-a=saved]");
    if (sel) sel.onchange = () => {
      const p = this.saved?.find((x) => x.id === sel.value);
      if (!p) return;
      this.points = [];
      this.line = unwrap(p.line);
      this.lineName = p.name;
      this.how = (p.how as typeof this.how) || "file";
      this.draw();
      void this.card.show(this.route());
      this.fit(this.line);
    };
    this.panel.querySelectorAll<HTMLButtonElement>("button[data-a]").forEach((b) => {
      b.onclick = async () => {
        const a = b.dataset.a;
        if (a === "undo") this.undo();
        if (a === "clear") { this.points = []; this.line = null; this.lineName = ""; this.card.close(); this.draw(); }
        if (a === "done") { this.toggle(false); return; }
        if (a === "height") { if (this.card.open) this.card.close(); else void this.card.show(this.route()); this.panelHtml(); }
        if (a === "cut") { this.setMode("cut"); }
        if (a === "list") {
          try { this.saved = (await get<{ paths: Saved[] }>("/elevation/paths")).paths; } catch { this.saved = []; this.msg = "Saved paths could not be read."; }
          this.panelHtml();
        }
        if (a === "del" && sel?.value) {
          try { await send("DELETE", `/elevation/paths/${encodeURIComponent(sel.value)}`); this.saved = this.saved?.filter((x) => x.id !== sel.value) ?? null; } catch { /* stays */ }
          this.panelHtml();
        }
      };
    });
  }
}

function esc(s: string): string {
  return s.replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);
}
