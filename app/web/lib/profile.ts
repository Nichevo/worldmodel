// The Height card (Height along a path): the ground height under a drawn path as a chart under the
// map, with named peaks, passes, undersea features and towns, distance ticks, figures for the whole
// path or a section dragged out on the chart, and a switch that stands the profile on the map
// beside the path. Heights come from the relief map's height tiles (lib/elevation.ts), and from
// LINZ's laser surveys for short paths in New Zealand; names from the app's server
// (/elevation/features: OpenStreetMap peaks, Natural Earth, GEBCO gazetteer, towns).
import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource } from "maplibre-gl";
import { send } from "@/lib/api";
import { cssVar } from "@/lib/colors";
import {
  type Figures, type LL, type Sample, figures, fmtHours, profileOf, tickStep, toCsv, toGpx,
} from "@/lib/elevation";

export type Feature = {
  id: string; name: string; kind: "peak" | "volcano" | "pass" | "depression" | "undersea" | "town"; what?: string;
  elevation: number | null; lon: number; lat: number; along_km: number; off_km: number; source: string; population?: number;
};
type FeatureAnswer = { features: Feature[]; corridor_km: number; notes: string[]; peaks_from: string };
type LidarAnswer = { heights: (number | null)[]; surveys?: string[]; covered?: number; note?: string | null; attribution?: string };

const SVGNS = "http://www.w3.org/2000/svg";
const NZ = [165.8, -47.5, 178.9, -34.0];
const esc = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const num = (v: number) => (Math.round(v) || 0).toLocaleString();
const wrap180 = (x: number) => ((((x + 180) % 360) + 360) % 360) - 180;

function svg<K extends keyof SVGElementTagNameMap>(tag: K, attrs: Record<string, string | number>, parent?: Element): SVGElementTagNameMap[K] {
  const e = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v));
  parent?.appendChild(e);
  return e;
}
function text(parent: Element, x: number, y: number, s: string, attrs: Record<string, string | number> = {}) {
  const t = svg("text", { x, y, ...attrs }, parent);
  t.textContent = s;
  return t;
}
const textW = (s: string, size = 12) => s.length * size * 0.56;

export type CardOptions = {
  reliefTiles: () => string;         // the height tiles' address ({z}/{x}/{y})
  onClose: () => void;
  units: () => "km" | "nm" | "mi";
  name: () => string;                // the path's name, for saving
  onSave: (name: string) => Promise<void>;
};

export class ProfileCard {
  el: HTMLDivElement;
  private chart: SVGSVGElement;
  private figs: HTMLDivElement;
  private head: HTMLDivElement;
  private note: HTMLDivElement;
  private line: LL[] = [];
  private samples: Sample[] = [];
  private feats: Feature[] = [];
  private notes: string[] = [];
  private zoom = 0;
  private laser: LidarAnswer | null = null;
  private fromZero = false;
  private standing = false;
  private sel: [number, number] | null = null;  // sample indices of the picked section
  private dragFrom: number | null = null;
  private hoverAt: number | null = null;
  private dot: maplibregl.Marker;
  private overlay: SVGSVGElement;
  private run = 0;
  private x0 = 0; private x1 = 0;
  private ro: ResizeObserver;

  constructor(private m: maplibregl.Map, private o: CardOptions) {
    this.el = document.createElement("div");
    this.el.className = "profile-card";
    this.el.hidden = true;
    this.head = document.createElement("div");
    this.head.className = "profile-head";
    this.chart = svg("svg", { class: "profile-chart", role: "img", "aria-label": "Ground height along the path" });
    this.figs = document.createElement("div");
    this.figs.className = "profile-figs";
    this.note = document.createElement("div");
    this.note.className = "profile-note";
    this.el.append(this.head, this.chart, this.figs, this.note);
    m.getContainer().appendChild(this.el);
    const d = document.createElement("div");
    d.className = "profile-dot";
    this.dot = new maplibregl.Marker({ element: d });
    this.overlay = svg("svg", { class: "profile-standing" });
    this.overlay.style.display = "none";
    m.getContainer().appendChild(this.overlay);
    this.ro = new ResizeObserver(() => this.drawChart());
    this.ro.observe(this.chart as unknown as Element);
    this.chart.addEventListener("pointermove", (e) => this.pointer(e));
    this.chart.addEventListener("pointerleave", () => { if (this.dragFrom === null) this.hover(null); });
    this.chart.addEventListener("pointerdown", (e) => {
      const i = this.indexAt(e);
      if (i === null) return;
      this.dragFrom = i;
      this.chart.setPointerCapture(e.pointerId);
    });
    this.chart.addEventListener("pointerup", (e) => {
      const i = this.indexAt(e);
      if (this.dragFrom !== null && i !== null) {
        const [a, b] = [Math.min(this.dragFrom, i), Math.max(this.dragFrom, i)];
        // A click (not a drag) clears the section; a drag of a few samples picks one.
        this.sel = b - a >= 3 ? [a, b] : null;
        this.drawAll();
      }
      this.dragFrom = null;
    });
    m.on("move", () => this.standing && this.drawStanding());
    m.on("resize", () => this.standing && this.drawStanding());
    // The pointer over the path on the map moves the marker on the chart too.
    m.on("mousemove", "measure-line", (e) => {
      if (this.el.hidden || !this.samples.length) return;
      this.hover(this.nearest(e.lngLat.lng, e.lngLat.lat));
    });
    m.on("mouseleave", "measure-line", () => this.hover(null));
  }

  get open() { return !this.el.hidden; }

  close() {
    this.el.hidden = true;
    this.overlay.style.display = "none";
    this.dot.remove();
    this.setSection([]);
    this.run++;
  }

  // Reads the heights and names for a path and draws the card (again when the path changes).
  async show(line: LL[]) {
    this.line = line;
    this.el.hidden = false;
    this.sel = null;
    this.laser = null;
    this.feats = [];
    this.notes = [];
    const run = ++this.run;
    this.samples = [];
    this.drawHead("Reading heights…");
    this.chart.replaceChildren();
    this.figs.replaceChildren();
    this.note.textContent = "";
    if (line.length < 2) {
      this.drawHead();
      this.note.textContent = "Click two or more places, draw freehand, pick a line on the map or load a file.";
      return;
    }
    const tiles = this.o.reliefTiles();
    const { samples, zoom } = await profileOf(line, tiles);
    if (run !== this.run) return;
    this.samples = samples;
    this.zoom = zoom;
    this.drawAll();
    const path = samples.filter((_, i) => i % 2 === 0 || i === samples.length - 1).map((s) => [+s.lng.toFixed(5), +s.lat.toFixed(5)]);
    const askNames = send<FeatureAnswer>("POST", "/elevation/features", { path }).then((a) => {
      if (run !== this.run) return;
      this.feats = a.features;
      this.notes = a.notes;
      this.drawAll();
    }).catch((e) => { if (run === this.run) { this.notes = [`Names near the path could not be read (${(e as Error).message}).`]; this.drawAll(); } });
    // Laser heights for short paths in New Zealand (the server says no when switched off or too long).
    const total = samples[samples.length - 1].km;
    const inNZ = samples.every((s) => { const x = wrap180(s.lng); return x >= NZ[0] && x <= NZ[2] && s.lat >= NZ[1] && s.lat <= NZ[3]; });
    if (inNZ && total <= 60) {
      this.drawHead("Reading laser heights…");
      try {
        const a = await send<LidarAnswer>("POST", "/elevation/lidar", { path: samples.map((s) => [+s.lng.toFixed(6), +s.lat.toFixed(6)]) });
        if (run !== this.run) return;
        if (a.heights.length === samples.length && (a.covered ?? 0) > 0) {
          this.laser = a;
          this.samples = samples.map((s, i) => ({ ...s, h: a.heights[i] ?? s.h }));
        } else if (a.note) this.notes = [...this.notes, a.note];
      } catch { /* the tiles' heights stay */ }
      if (run !== this.run) return;
      this.drawAll();
    }
    await askNames;
  }

  private drawAll() {
    this.drawHead();
    this.drawChart();
    this.drawFigures();
    this.setSection(this.sel ? this.samples.slice(this.sel[0], this.sel[1] + 1).map((s) => [s.lng, s.lat] as LL) : []);
    if (this.standing) this.drawStanding();
  }

  private fmtKm(km: number, short = false) {
    const u = this.o.units();
    const v = km * (u === "km" ? 1 : u === "nm" ? 1 / 1.852 : 1 / 1.609344);
    return `${v >= 100 ? num(v) : v >= 10 || short ? v.toFixed(1) : v.toFixed(2)} ${u === "nm" ? "NM" : u}`;
  }

  get cardHeight() { return this.el.hidden ? 0 : this.el.offsetHeight; }

  private drawHead(busy?: string) {
    const src = this.laser ? `LINZ laser surveys (${Math.round((this.laser.covered ?? 0) * 100)}% of the path), height tiles elsewhere` : `height tiles (zoom ${this.zoom})`;
    this.head.innerHTML = `<b>Height along the path</b>`
      + `<span class="profile-seg" role="group" aria-label="Height scale"><button type="button" data-s="fit" class="${this.fromZero ? "" : "on"}" aria-pressed="${!this.fromZero}">Fit</button><button type="button" data-s="zero" class="${this.fromZero ? "on" : ""}" aria-pressed="${this.fromZero}">From sea level</button></span>`
      + `<label class="profile-tick"><input type="checkbox" data-a="stand" ${this.standing ? "checked" : ""}> Standing on the map</label>`
      + `<span class="muted small">${busy ? esc(busy) : this.samples.length ? `From ${esc(src)}` : ""}</span>`
      + `<span class="profile-acts"><button type="button" data-a="csv" title="Copy the heights as CSV (km, lon, lat, height)">Copy CSV</button>`
      + `<button type="button" data-a="gpx" title="Save the path with its heights as a GPX file">GPX</button>`
      + `<button type="button" data-a="save" title="Keep this path in your list of saved paths">Save path</button>`
      + `<button type="button" data-a="close" aria-label="Close the height card" title="Close">×</button></span>`;
    this.head.querySelectorAll<HTMLButtonElement>("button[data-s]").forEach((b) => {
      b.onclick = () => { this.fromZero = b.dataset.s === "zero"; this.drawAll(); };
    });
    this.head.querySelector<HTMLInputElement>("input[data-a=stand]")!.onchange = (e) => {
      this.standing = (e.target as HTMLInputElement).checked;
      this.overlay.style.display = this.standing ? "" : "none";
      // Standing on the map: the chart folds away so the map has the room, and the map moves out
      // to show the path with the band beside it.
      this.el.classList.toggle("slim", this.standing);
      if (this.standing) { this.fitStanding(); this.drawStanding(); }
    };
    this.head.querySelectorAll<HTMLButtonElement>("button[data-a]").forEach((b) => {
      b.onclick = async () => {
        const a = b.dataset.a;
        if (a === "close") { this.close(); this.o.onClose(); return; }
        if (!this.samples.length) return;
        if (a === "csv") {
          try { await navigator.clipboard.writeText(toCsv(this.samples)); b.textContent = "Copied"; } catch { b.textContent = "Could not copy"; }
          setTimeout(() => { b.textContent = "Copy CSV"; }, 1500);
        }
        if (a === "gpx") {
          const name = this.o.name() || "path";
          const url = URL.createObjectURL(new Blob([toGpx(name, this.samples)], { type: "application/gpx+xml" }));
          const link = document.createElement("a");
          link.href = url;
          link.download = `${name.replace(/[^\w\- ]+/g, "").trim() || "path"}.gpx`;
          link.click();
          setTimeout(() => URL.revokeObjectURL(url), 5000);
        }
        if (a === "save") this.askName(b);
      };
    });
  }

  private askName(btn: HTMLButtonElement) {
    const box = document.createElement("span");
    box.className = "profile-save";
    box.innerHTML = `<input type="text" aria-label="Name for the path" maxlength="120"><button type="button">Save</button>`;
    const input = box.querySelector("input")!;
    input.value = this.o.name();
    btn.replaceWith(box);
    input.focus();
    input.select();
    const go = async () => {
      try { await this.o.onSave(input.value.trim() || "Path"); box.textContent = "Saved"; } catch (e) { box.textContent = `Not saved: ${(e as Error).message}`; }
      setTimeout(() => this.drawHead(), 1800);
    };
    box.querySelector("button")!.onclick = go;
    input.onkeydown = (e) => { e.stopPropagation(); if (e.key === "Enter") void go(); if (e.key === "Escape") this.drawHead(); };
  }

  // ------------------------------------------------------------------------- the chart
  private scale() {
    const hs = this.samples.map((s) => s.h).filter((h): h is number => h !== null);
    const peaks = this.feats.filter((f) => f.elevation !== null && f.kind !== "town" && f.kind !== "undersea").map((f) => f.elevation as number);
    let lo = Math.min(...hs), hi = Math.max(...hs, ...peaks.filter((p) => p <= Math.max(...hs) * 1.6 + 200));
    if (this.fromZero) { lo = Math.min(0, lo); hi = Math.max(hi, 0); }
    const pad = Math.max(10, (hi - lo) * 0.08);
    if (!this.fromZero || lo < 0) lo -= pad;
    hi += pad;
    return { lo, hi };
  }

  private drawChart() {
    const g = this.chart;
    g.replaceChildren();
    const W = g.clientWidth || 600, H = g.clientHeight || 220;
    g.setAttribute("viewBox", `0 0 ${W} ${H}`);
    if (!this.samples.length || this.samples.every((s) => s.h === null)) {
      if (this.samples.length) text(g, 12, 30, "No heights came for this path (the height tiles could not be read).", { class: "profile-muted" });
      return;
    }
    const total = this.samples[this.samples.length - 1].km || 1;
    const top = 54, bottom = H - 40, X0 = 64, X1 = W - 14;
    this.x0 = X0; this.x1 = X1;
    const { lo, hi } = this.scale();
    const sx = (km: number) => X0 + ((X1 - X0) * km) / total;
    const sy = (h: number) => bottom - ((bottom - top) * (h - lo)) / (hi - lo || 1);
    const ink = cssVar("--ink"), grid = cssVar("--grid") || "#ddd";
    // Height lines
    const step = tickStep(hi - lo) * 1.25;
    const nice = [1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 2500, 5000].find((v) => v >= step / 1.25) ?? 1000;
    for (let v = Math.ceil(lo / nice) * nice; v <= hi; v += nice) {
      svg("line", { x1: X0, x2: X1, y1: sy(v), y2: sy(v), stroke: grid }, g);
      text(g, X0 - 5, sy(v) + 4, `${num(v)} m`, { "text-anchor": "end", class: "profile-axis" });
    }
    if (this.sel) {
      const [a, b] = this.sel;
      svg("rect", { x: sx(this.samples[a].km), y: top - 6, width: sx(this.samples[b].km) - sx(this.samples[a].km), height: bottom - top + 6, class: "profile-sel" }, g);
    }
    // Sea below zero, then the ground over it
    if (lo < 0) svg("rect", { x: X0, y: Math.max(top, sy(0)), width: X1 - X0, height: bottom - Math.max(top, sy(0)), class: "profile-water" }, g);
    let d = "", line = "", pen = false;
    for (const s of this.samples) {
      if (s.h === null) { pen = false; continue; }
      const xy = `${sx(s.km).toFixed(1)},${sy(s.h).toFixed(1)}`;
      line += (pen ? "L" : "M") + xy;
      pen = true;
    }
    const known = this.samples.filter((s) => s.h !== null) as (Sample & { h: number })[];
    d = `M${sx(known[0].km)},${bottom}` + known.map((s) => `L${sx(s.km).toFixed(1)},${sy(s.h).toFixed(1)}`).join("") + `L${sx(known[known.length - 1].km)},${bottom}Z`;
    svg("path", { d, class: "profile-ground" }, g);
    svg("path", { d: line, class: "profile-line" }, g);
    if (lo < 0 && sy(0) > top) svg("line", { x1: X0, x2: X1, y1: sy(0), y2: sy(0), class: "profile-sealevel" }, g);
    // Distance ticks
    const kstep = tickStep(total);
    for (let k = 0; k <= total + 1e-9; k += kstep) {
      svg("line", { x1: sx(k), x2: sx(k), y1: bottom, y2: bottom + 5, stroke: ink }, g);
      text(g, sx(k), bottom + 17, k === 0 ? `0 ${this.o.units() === "nm" ? "NM" : this.o.units()}` : this.fmtKm(k).replace(/ \w+$/, ""), { "text-anchor": "middle", class: "profile-axis" });
    }
    // Vertical stretch: how much taller the heights are drawn than the distances.
    const ex = ((total * 1000) / (X1 - X0)) / ((hi - lo) / (bottom - top));
    if (ex > 1.5) text(g, X1, top - 40, `heights ×${ex >= 100 ? num(ex) : ex.toFixed(0)}`, { "text-anchor": "end", class: "profile-axis" });
    this.drawNames(g, sx, sy, top, bottom, total, X0, X1);
    // The pointer's place
    if (this.hoverAt !== null) {
      const s = this.samples[this.hoverAt];
      const x = sx(s.km);
      svg("line", { x1: x, x2: x, y1: top - 6, y2: bottom, class: "profile-hover" }, g);
      if (s.h !== null) svg("circle", { cx: x, cy: sy(s.h), r: 4.5, class: "profile-hover-dot" }, g);
      const label = `${this.fmtKm(s.km)} · ${s.h === null ? "no height" : `${num(s.h)} m`}`;
      const right = x + textW(label) + 12 < X1;
      const ly = s.h === null ? bottom - 6 : Math.max(top + 4, sy(s.h) - 10);
      text(g, x + (right ? 7 : -7), ly, label, { "text-anchor": right ? "start" : "end", class: "profile-hover-text" });
    }
  }

  // Peaks and passes along the top in up to three rows (highest first, none overlapping); towns
  // along the bottom; undersea features by the sea floor.
  private drawNames(g: SVGSVGElement, sx: (k: number) => number, sy: (h: number) => number, top: number, bottom: number, total: number, X0: number, X1: number) {
    const near = (f: Feature) => f.along_km >= -0.01 && f.along_km <= total + 0.01;
    const hAt = (km: number) => {
      const i = Math.round((km / total) * (this.samples.length - 1));
      return this.samples[Math.max(0, Math.min(this.samples.length - 1, i))]?.h ?? 0;
    };
    const tight = (f: Feature) => f.off_km <= Math.max(0.2, total / 400);
    const rows: [number, number][][] = [[], [], []];
    const fits = (r: number, a: number, b: number) => rows[r].every(([x, y]) => b < x - 6 || a > y + 6);
    const peaks = this.feats.filter((f) => near(f) && (f.kind === "peak" || f.kind === "volcano" || f.kind === "pass"))
      .sort((a, b) => Number(a.kind === "pass") - Number(b.kind === "pass") || (b.elevation ?? hAt(b.along_km)) - (a.elevation ?? hAt(a.along_km)));
    let shown = 0;
    for (const f of peaks) {
      if (shown >= 14) break;
      const x = sx(f.along_km);
      const ground = hAt(f.along_km);
      const label = `${f.name}${f.elevation !== null ? ` · ${num(f.elevation)} m` : ""}${tight(f) ? "" : ` (${this.fmtKm(f.off_km, true)} off)`}`;
      const w = textW(label, 12);
      const leftSide = x + w + 4 > X1;
      const [a, b] = leftSide ? [x - w - 4, x] : [x, x + w + 4];
      if (a < X0 - 40) continue;
      const r = [0, 1, 2].find((i) => fits(i, a, b));
      if (r === undefined) continue;
      rows[r].push([a, b]);
      shown++;
      const ly = 14 + r * 14;
      const own = f.kind === "pass" ? ground : Math.max(f.elevation ?? ground, ground);
      const y = sy(own);
      svg("line", { x1: x, x2: x, y1: ly + 3, y2: y - (f.kind === "pass" ? 2 : 8), class: "profile-leader" }, g);
      if (f.kind === "pass") svg("path", { d: `M${x - 6},${y - 7}L${x},${y - 1}L${x + 6},${y - 7}`, class: "profile-pass" }, g);
      else {
        svg("path", { d: `M${x - 5.5},${y + 3}L${x},${y - 7}L${x + 5.5},${y + 3}Z`, class: tight(f) ? "profile-peak" : "profile-peak off" }, g);
        if (!tight(f) && sy(ground) - y > 6) svg("line", { x1: x, x2: x, y1: y + 3, y2: sy(ground), class: "profile-offline" }, g);
      }
      const t = text(g, x + (leftSide ? -4 : 4), ly, label, { "text-anchor": leftSide ? "end" : "start", class: f.kind === "pass" ? "profile-name pass" : "profile-name" });
      const tip = svg("title", {}, t);
      tip.textContent = `${f.name}: ${f.kind}${f.elevation !== null ? `, ${num(f.elevation)} m` : ""}, ${this.fmtKm(f.along_km)} along, ${this.fmtKm(f.off_km)} from the path (${f.source})`;
    }
    // Undersea mountains, ridges and trenches: by the sea floor
    const deep: [number, number][] = [];
    for (const f of this.feats.filter((f) => near(f) && f.kind === "undersea").slice(0, 30)) {
      const x = sx(f.along_km), y = sy(hAt(f.along_km));
      const w = textW(f.name, 11);
      if (deep.some(([a, b]) => !(x + w < a - 6 || x > b + 6)) || x + w > X1) continue;
      deep.push([x, x + w]);
      svg("circle", { cx: x, cy: y, r: 2.5, class: "profile-undersea" }, g);
      text(g, x + 4, Math.min(bottom - 4, y + 14), f.name, { class: "profile-undersea-name" });
    }
    // Towns along the bottom, biggest first
    const taken: [number, number][] = [];
    const towns = this.feats.filter((f) => near(f) && f.kind === "town").sort((a, b) => (b.population ?? 0) - (a.population ?? 0));
    for (const f of towns) {
      const x = sx(f.along_km), w = textW(f.name, 11);
      const [a, b] = [Math.max(X0 - 30, x - w / 2), Math.min(X1 + 10, x + w / 2)];
      if (taken.some(([p, q]) => !(b < p - 8 || a > q + 8))) continue;
      taken.push([a, b]);
      text(g, (a + b) / 2, bottom + 32, f.name, { "text-anchor": "middle", class: "profile-town" });
    }
  }

  private drawFigures() {
    if (!this.samples.length) { this.figs.replaceChildren(); return; }
    const [a, b] = this.sel ?? [0, this.samples.length - 1];
    const f: Figures = figures(this.samples, a, b);
    const peakNear = (s: Sample | null) => {
      if (!s) return "";
      const p = this.feats.filter((x) => x.kind !== "town" && x.kind !== "undersea" && Math.abs(x.along_km - s.km) < Math.max(0.5, f.km / 50))
        .sort((x, y) => x.off_km - y.off_km)[0];
      return p ? `, by ${p.name}` : "";
    };
    const cells: [string, string][] = [
      [this.fmtKm(f.km), this.sel ? `picked section (${this.fmtKm(this.samples[a].km)} to ${this.fmtKm(this.samples[b].km)})` : "length"],
      [`${num(f.climb)} m`, "total climb"],
      [`${num(f.descent)} m`, "total descent"],
      [f.high ? `${num(f.high.h ?? 0)} m` : "–", `highest, at ${f.high ? this.fmtKm(f.high.km) : ""}${peakNear(f.high)}`],
      [f.low ? `${num(f.low.h ?? 0)} m` : "–", f.sea ? "deepest (sea floor)" : "lowest"],
    ];
    if (f.steepest) cells.push([`${f.steepest.pct.toFixed(f.steepest.pct >= 10 ? 0 : 1)}%`, `steepest ${f.km >= 10 ? "1 km" : this.fmtKm(f.km / 10)} (${this.fmtKm(f.steepest.fromKm)} to ${this.fmtKm(f.steepest.toKm)})`]);
    if (f.walkH !== null) cells.push([fmtHours(f.walkH), "on foot, roughly (5 km/h plus 1 h per 600 m up)"]);
    this.figs.innerHTML = cells.map(([v, l]) => `<div><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join("")
      + (this.sel ? `<div><button type="button" class="link small" data-a="whole">Whole path</button></div>` : `<div><span>Drag across the chart to pick a section.</span></div>`);
    const whole = this.figs.querySelector<HTMLButtonElement>("button[data-a=whole]");
    if (whole) whole.onclick = () => { this.sel = null; this.drawAll(); };
    const named = this.feats.filter((x) => x.kind !== "town").length;
    const bits = [...this.notes];
    if (this.laser?.attribution) bits.push(this.laser.attribution);
    bits.push(`Heights: AWS Terrain Tiles (SRTM and others, about ${Math.round((156543 * Math.cos((this.samples[0].lat * Math.PI) / 180)) / 2 ** this.zoom)} m pixels here; sea floor from ocean surveys). ${named} named places within reach of the path.`);
    this.note.textContent = bits.join(" ");
  }

  // ------------------------------------------------------------------------- pointer
  private indexAt(e: PointerEvent): number | null {
    if (!this.samples.length) return null;
    const r = this.chart.getBoundingClientRect();
    const W = this.chart.clientWidth || r.width;
    const x = ((e.clientX - r.left) / r.width) * W;
    const t = (x - this.x0) / (this.x1 - this.x0);
    if (t < -0.02 || t > 1.02) return null;
    const total = this.samples[this.samples.length - 1].km;
    const km = Math.max(0, Math.min(1, t)) * total;
    return Math.round((km / (total || 1)) * (this.samples.length - 1));
  }

  private pointer(e: PointerEvent) {
    const i = this.indexAt(e);
    if (this.dragFrom !== null && i !== null) {
      const [a, b] = [Math.min(this.dragFrom, i), Math.max(this.dragFrom, i)];
      this.sel = b - a >= 3 ? [a, b] : null;
    }
    this.hover(i);
  }

  private nearest(lng: number, lat: number): number {
    let best = 0, bd = Infinity;
    const k = Math.cos((lat * Math.PI) / 180);
    this.samples.forEach((s, i) => {
      const dx = (wrap180(s.lng - lng)) * k, dy = s.lat - lat;
      const d = dx * dx + dy * dy;
      if (d < bd) { bd = d; best = i; }
    });
    return best;
  }

  private hover(i: number | null) {
    this.hoverAt = i;
    if (i === null) this.dot.remove();
    else {
      const s = this.samples[i];
      this.dot.setLngLat([s.lng, s.lat]).addTo(this.m);
    }
    this.drawChart();
    if (this.dragFrom !== null) this.drawFigures();
  }

  // The picked section, drawn over the path on the map.
  private setSection(line: LL[]) {
    const m = this.m;
    if (!m.getSource("profile-section")) {
      if (!line.length || !m.isStyleLoaded()) return;
      m.addSource("profile-section", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      m.addLayer({ id: "profile-section", type: "line", source: "profile-section", layout: { "line-cap": "round" },
        paint: { "line-color": cssVar("--accent") || "#ff2e7e", "line-width": 5 } });
    }
    (m.getSource("profile-section") as GeoJSONSource).setData({ type: "FeatureCollection",
      features: line.length > 1 ? [{ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: line } }] : [] });
  }

  // ------------------------------------------------------------------------- standing on the map
  private fitStanding() {
    if (!this.samples.length) return;
    const xs = this.samples.map((p) => p.lng), ys = this.samples.map((p) => p.lat);
    const box = this.m.getContainer();
    const pad = Math.round(Math.min(box.clientWidth, box.clientHeight) * 0.18);
    this.m.fitBounds([[Math.min(...xs), Math.min(...ys)], [Math.max(...xs), Math.max(...ys)]],
      { padding: { top: pad, left: pad, right: pad, bottom: pad + this.el.offsetHeight }, maxZoom: 14, duration: 500 });
  }

  // The profile drawn on the map as a band beside the straight line from the start to the end, on
  // the side away from the path, with lines from each distance tick back to the path and the
  // highest named peaks out beyond the band.
  private drawStanding() {
    const g = this.overlay;
    g.replaceChildren();
    const box = this.m.getContainer();
    const W = box.clientWidth, H = box.clientHeight;
    g.setAttribute("viewBox", `0 0 ${W} ${H}`);
    if (!this.samples.length) return;
    const P = this.samples.map((s) => this.m.project([s.lng, s.lat]));
    const A = P[0], B = P[P.length - 1];
    const L = Math.hypot(B.x - A.x, B.y - A.y);
    if (L < 120) {
      text(g, 12, H - 12, "Zoom out or draw a longer path to stand the profile on the map.", { class: "profile-standing-note" });
      return;
    }
    const ux = (B.x - A.x) / L, uy = (B.y - A.y) / L;
    let nx = -uy, ny = ux;
    const offs = P.map((p) => (p.x - A.x) * nx + (p.y - A.y) * ny);
    const mean = offs.reduce((a, b) => a + b, 0) / offs.length;
    if (mean > 0) { nx = -nx; ny = -ny; }  // the band goes on the side away from the path
    const away = Math.max(0, ...P.map((p) => (p.x - A.x) * nx + (p.y - A.y) * ny));
    const base = away + 26;
    const band = Math.min(220, Math.max(60, L * 0.28));
    const hs = this.samples.map((s) => s.h).filter((h): h is number => h !== null);
    const lo = Math.min(0, ...hs), hi = Math.max(...hs) || 1;
    const total = this.samples[this.samples.length - 1].km || 1;
    const at = (km: number, off: number) => [A.x + ux * L * (km / total) + nx * off, A.y + uy * L * (km / total) + ny * off];
    const hOff = (h: number) => base + (band * (h - lo)) / (hi - lo || 1);
    const pts = this.samples.filter((s) => s.h !== null).map((s) => at(s.km, hOff(s.h as number)));
    const [b0, b1] = [at(0, base), at(total, base)];
    svg("path", { d: `M${b0.join(",")}L${pts.map((p) => p.map((v) => v.toFixed(1)).join(",")).join("L")}L${b1.join(",")}Z`, class: "profile-standing-band" }, g);
    svg("line", { x1: b0[0], y1: b0[1], x2: b1[0], y2: b1[1], class: "profile-standing-base" }, g);
    let kstep = tickStep(total);
    while ((L * kstep) / total < 70) kstep *= 2;  // room for each tick's label
    const angle = (Math.atan2(uy, ux) * 180) / Math.PI;
    for (let k = 0; k <= total + 1e-9; k += kstep) {
      const [x, y] = at(k, base);
      const i = Math.round((k / total) * (this.samples.length - 1));
      const p = P[Math.min(P.length - 1, i)];
      svg("line", { x1: x, y1: y, x2: p.x, y2: p.y, class: "profile-standing-leader" }, g);
      const [tx, ty] = at(k, base - 10);
      const up = angle > 90 || angle < -90 ? angle + 180 : angle;
      text(g, tx, ty, k === 0 ? `0 ${this.o.units() === "nm" ? "NM" : this.o.units()}` : this.fmtKm(k), { transform: `rotate(${up.toFixed(1)} ${tx.toFixed(1)} ${ty.toFixed(1)})`, "text-anchor": "middle", class: "profile-standing-tick" });
    }
    const peaks = this.feats.filter((f) => (f.kind === "peak" || f.kind === "volcano") && f.elevation !== null)
      .sort((a, b) => (b.elevation as number) - (a.elevation as number));
    const used: number[] = [];
    for (const f of peaks) {
      if (used.length >= 8) break;
      const t = f.along_km / total;
      if (used.some((u) => Math.abs(u - t) < 0.06)) continue;
      used.push(t);
      const i = Math.round(t * (this.samples.length - 1));
      const h = Math.max(this.samples[i]?.h ?? 0, f.elevation as number);
      const [px, py] = at(f.along_km, hOff(Math.min(h, hi)));
      const [lx, ly] = at(f.along_km, base + band + 30);
      svg("line", { x1: px, y1: py, x2: lx, y2: ly, class: "profile-standing-leader" }, g);
      const right = nx >= 0;
      text(g, lx + (right ? 4 : -4), ly + 4, `${f.name} · ${num(f.elevation as number)} m`, { "text-anchor": right ? "start" : "end", class: "profile-standing-name" });
    }
  }
}
