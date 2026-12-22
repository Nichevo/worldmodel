// Height along a path (the ruler's Height card): the ground height under a drawn path, read in the
// browser from the same height tiles the relief map uses (AWS Terrain Tiles, "terrarium" PNGs:
// height = R * 256 + G + B / 256 - 32768 metres, sea floor below zero), and the figures worked out
// from it (climb, descent, steepest kilometre, walking time). Also reads and writes path files
// (GPX, KML, GeoJSON).
import { distanceKm } from "@/lib/distance";

export type LL = [number, number];
export type Sample = { km: number; lng: number; lat: number; h: number | null };

export const SAMPLES = 800;

// Points every `step` km along a line of [lng, lat] (straight between its points, which are close
// together for great-circle legs and freehand lines), always keeping the first and last.
export function resample(line: LL[], n = SAMPLES): { km: number; at: LL }[] {
  if (line.length < 2) return line.map((p) => ({ km: 0, at: p }));
  const cum = [0];
  for (let i = 1; i < line.length; i++) cum.push(cum[i - 1] + distanceKm(line[i - 1], line[i]));
  const total = cum[cum.length - 1];
  const out: { km: number; at: LL }[] = [];
  let j = 1;
  for (let k = 0; k < n; k++) {
    const d = (total * k) / (n - 1);
    while (j < line.length - 1 && cum[j] < d) j++;
    const seg = cum[j] - cum[j - 1];
    const t = seg > 0 ? Math.min(1, Math.max(0, (d - cum[j - 1]) / seg)) : 0;
    const [a, b] = [line[j - 1], line[j]];
    out.push({ km: d, at: [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t] });
  }
  return out;
}

// The tile zoom whose pixels are about an eighth of the gap between samples, so a sample falls on a
// pixel of its own rather than an average of a wide stretch (no finer than 14, and coarser when the
// path would need too many tiles).
export function tileZoom(lengthKm: number, midLat: number, n = SAMPLES): number {
  const stepM = Math.max(5, (lengthKm * 1000) / n / 8);
  const z = Math.log2((156543 * Math.cos((midLat * Math.PI) / 180)) / stepM);
  return Math.max(1, Math.min(14, Math.floor(z)));
}

const tileXY = (lng: number, lat: number, z: number) => {
  const n = 2 ** z;
  const x = ((((lng + 180) / 360) % 1) + 1) % 1 * n;
  const s = Math.sin((Math.max(-85.05, Math.min(85.05, lat)) * Math.PI) / 180);
  const y = (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * n;
  return [x, y];
};

export const terrarium = (r: number, g: number, b: number) => r * 256 + g + b / 256 - 32768;

type Pixels = { w: number; h: number; data: Uint8ClampedArray } | null;
const tileCache = new Map<string, Promise<Pixels>>();

async function loadTile(url: string): Promise<Pixels> {
  try {
    const res = await fetch(url);
    if (!res.ok || res.headers.get("X-Tile-Missing")) return null;
    const bmp = await createImageBitmap(await res.blob());
    const c = document.createElement("canvas");
    c.width = bmp.width;
    c.height = bmp.height;
    const ctx = c.getContext("2d", { willReadFrequently: true });
    if (!ctx) return null;
    ctx.drawImage(bmp, 0, 0);
    return { w: bmp.width, h: bmp.height, data: ctx.getImageData(0, 0, bmp.width, bmp.height).data };
  } catch {
    return null;
  }
}

function tile(template: string, z: number, x: number, y: number): Promise<Pixels> {
  const url = template.replace("{z}", String(z)).replace("{x}", String(x)).replace("{y}", String(y));
  let p = tileCache.get(url);
  if (!p) {
    p = loadTile(url);
    tileCache.set(url, p);
    if (tileCache.size > 400) tileCache.delete(tileCache.keys().next().value as string);
  }
  return p;
}

// Heights at each point (bilinear between the four nearest pixels), null where no tile came.
export async function heightsAt(points: LL[], template: string, z: number): Promise<(number | null)[]> {
  const n = 2 ** z;
  const need = new Map<string, [number, number]>();
  const where = points.map(([lng, lat]) => {
    const [fx, fy] = tileXY(lng, lat, z);
    const tx = Math.floor(fx) % n, ty = Math.max(0, Math.min(n - 1, Math.floor(fy)));
    need.set(`${tx}/${ty}`, [tx, ty]);
    return { tx, ty, px: (fx - Math.floor(fx)) * 256, py: (fy - Math.floor(fy)) * 256 };
  });
  const got = new Map<string, Pixels>();
  await Promise.all([...need].map(async ([k, [x, y]]) => { got.set(k, await tile(template, z, x, y)); }));
  return where.map(({ tx, ty, px, py }) => {
    const t = got.get(`${tx}/${ty}`);
    if (!t) return null;
    const sx = (px * t.w) / 256 - 0.5, sy = (py * t.h) / 256 - 0.5;
    const x0 = Math.max(0, Math.min(t.w - 1, Math.floor(sx))), y0 = Math.max(0, Math.min(t.h - 1, Math.floor(sy)));
    const x1 = Math.min(t.w - 1, x0 + 1), y1 = Math.min(t.h - 1, y0 + 1);
    const fx = Math.max(0, Math.min(1, sx - x0)), fy = Math.max(0, Math.min(1, sy - y0));
    const v = (x: number, y: number) => { const i = (y * t.w + x) * 4; return terrarium(t.data[i], t.data[i + 1], t.data[i + 2]); };
    const h = v(x0, y0) * (1 - fx) * (1 - fy) + v(x1, y0) * fx * (1 - fy) + v(x0, y1) * (1 - fx) * fy + v(x1, y1) * fx * fy;
    return Number.isFinite(h) && h > -11500 && h < 9000 ? Math.round(h * 10) / 10 : null;
  });
}

// The ground height along a line: samples, and the zoom they were read at.
export async function profileOf(line: LL[], template: string, n = SAMPLES): Promise<{ samples: Sample[]; zoom: number }> {
  const pts = resample(line, n);
  const total = pts.length ? pts[pts.length - 1].km : 0;
  const mid = pts.length ? pts[Math.floor(pts.length / 2)].at[1] : 0;
  let z = tileZoom(total, mid, n);
  // No more than about 300 tiles for one path: a continent-long line drops a zoom step or two.
  const count = (zz: number) => new Set(pts.map(({ at }) => tileXY(at[0], at[1], zz).map(Math.floor).join("/"))).size;
  while (z > 1 && count(z) > 300) z--;
  const hs = await heightsAt(pts.map((p) => p.at), template, z);
  return { samples: pts.map((p, i) => ({ km: p.km, lng: p.at[0], lat: p.at[1], h: hs[i] })), zoom: z };
}

export type Figures = {
  km: number; climb: number; descent: number; high: Sample | null; low: Sample | null;
  steepest: { pct: number; fromKm: number; toKm: number } | null; walkH: number | null; sea: boolean;
};

// Climb and descent count only rises and falls bigger than the tiles' noise (a 5 m dead band for
// short paths, more for long ones read at coarser zooms); the steepest stretch is over 1 km, or a
// tenth of a short path.
export function figures(s: Sample[], from = 0, to = s.length - 1): Figures {
  const part = s.slice(Math.max(0, from), Math.min(s.length - 1, to) + 1).filter((p) => p.h !== null) as (Sample & { h: number })[];
  const km = part.length ? part[part.length - 1].km - part[0].km : 0;
  if (part.length < 2) return { km, climb: 0, descent: 0, high: null, low: null, steepest: null, walkH: null, sea: false };
  const band = km > 200 ? 20 : km > 30 ? 10 : 5;
  let climb = 0, descent = 0, ref = part[0].h;
  let high = part[0], low = part[0];
  for (const p of part) {
    if (p.h - ref >= band) { climb += p.h - ref; ref = p.h; } else if (ref - p.h >= band) { descent += ref - p.h; ref = p.h; }
    if (p.h > high.h) high = p;
    if (p.h < low.h) low = p;
  }
  const span = Math.min(1, km / 10);
  let steepest: Figures["steepest"] = null;
  let j = 0;
  for (let i = 0; i < part.length; i++) {
    while (j < part.length - 1 && part[j].km - part[i].km < span) j++;
    const run = part[j].km - part[i].km;
    if (run < span * 0.9) break;
    const pct = (Math.abs(part[j].h - part[i].h) / (run * 1000)) * 100;
    if (!steepest || pct > steepest.pct) steepest = { pct, fromKm: part[i].km, toKm: part[j].km };
  }
  const sea = low.h < -5;
  // Naismith's rule: 5 km an hour plus an hour for every 600 m climbed (on foot, on land only).
  const walkH = !sea && km <= 150 ? km / 5 + climb / 600 : null;
  return { km, climb: Math.round(climb), descent: Math.round(descent), high, low, steepest, walkH, sea };
}

export function fmtHours(h: number): string {
  if (h >= 24) return `${Math.floor(h / 24)} d ${Math.round(h % 24)} h`;
  const m = Math.round(h * 60);
  return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
}

// ---------------------------------------------------------------------------- path files
export type PathFile = { name: string; line: LL[] };

// A GPX track or route, a KML line, or a GeoJSON line (the longest one, or all of a track's parts
// joined): longitudes kept continuous over the date line.
export function readPathFile(text: string, fileName = ""): PathFile | null {
  const name = fileName.replace(/\.[^.]+$/, "") || "Path";
  const trimmed = text.trim();
  let lines: LL[][] = [];
  let title = "";
  if (trimmed.startsWith("{")) {
    try {
      const g = JSON.parse(trimmed);
      const geoms: { type: string; coordinates: unknown }[] = [];
      const walk = (o: { type?: string; features?: unknown[]; geometry?: unknown; geometries?: unknown[]; properties?: { name?: string } }) => {
        if (!o || typeof o !== "object") return;
        if (o.type === "FeatureCollection") (o.features ?? []).forEach((f) => walk(f as typeof o));
        else if (o.type === "Feature") { title ||= o.properties?.name ?? ""; walk(o.geometry as typeof o); }
        else if (o.type === "GeometryCollection") (o.geometries ?? []).forEach((f) => walk(f as typeof o));
        else if (o.type) geoms.push(o as { type: string; coordinates: unknown });
      };
      walk(g);
      for (const gm of geoms) {
        if (gm.type === "LineString") lines.push((gm.coordinates as number[][]).map((c) => [c[0], c[1]]));
        if (gm.type === "MultiLineString") lines.push(...(gm.coordinates as number[][][]).map((l) => l.map((c) => [c[0], c[1]] as LL)));
      }
    } catch {
      return null;
    }
  } else {
    const doc = new DOMParser().parseFromString(trimmed, "application/xml");
    if (doc.getElementsByTagName("parsererror").length) return null;
    const byTag = (el: Document | Element, tag: string) => Array.from(el.getElementsByTagNameNS("*", tag));
    title = byTag(doc, "name")[0]?.textContent?.trim() ?? "";
    const pts = (els: Element[]) => els.map((p) => [Number(p.getAttribute("lon")), Number(p.getAttribute("lat"))] as LL);
    for (const seg of byTag(doc, "trkseg")) lines.push(pts(byTag(seg, "trkpt")));
    if (!lines.length) for (const rte of byTag(doc, "rte")) lines.push(pts(byTag(rte, "rtept")));
    for (const c of byTag(doc, "coordinates")) {
      const l = (c.textContent ?? "").trim().split(/\s+/).map((t) => t.split(",").map(Number)).filter((v) => v.length >= 2).map((v) => [v[0], v[1]] as LL);
      if (l.length >= 2) lines.push(l);
    }
    // KML 2.2 gx:Track
    for (const tr of byTag(doc, "Track")) {
      const l = byTag(tr, "coord").map((c) => (c.textContent ?? "").trim().split(/\s+/).map(Number)).map((v) => [v[0], v[1]] as LL);
      if (l.length >= 2) lines.push(l);
    }
  }
  lines = lines.map((l) => l.filter(([x, y]) => Number.isFinite(x) && Number.isFinite(y) && Math.abs(y) <= 90)).filter((l) => l.length >= 2);
  if (!lines.length) return null;
  // A track in several parts that follow on is joined; otherwise the longest part.
  let line: LL[] = lines.reduce((a, b) => (b.length > a.length ? b : a));
  const joined = lines.flat();
  if (lines.length > 1 && lines.every((l, i) => i === 0 || distanceKm(lines[i - 1][lines[i - 1].length - 1], l[0]) < 1)) line = joined;
  return { name: title || name, line: unwrap(line) };
}

export function unwrap(line: LL[]): LL[] {
  const out: LL[] = [];
  let prev = line[0]?.[0] ?? 0;
  for (const [x, y] of line) {
    let lng = x;
    while (lng - prev > 180) lng -= 360;
    while (lng - prev < -180) lng += 360;
    prev = lng;
    out.push([lng, y]);
  }
  return out;
}

const xml = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const wrap180 = (x: number) => ((((x + 180) % 360) + 360) % 360) - 180;

export function toGpx(name: string, samples: Sample[]): string {
  const pts = samples.map((p) => `<trkpt lat="${p.lat.toFixed(6)}" lon="${wrap180(p.lng).toFixed(6)}">${p.h !== null ? `<ele>${p.h.toFixed(1)}</ele>` : ""}</trkpt>`);
  return `<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1" creator="worldmodel" xmlns="http://www.topografix.com/GPX/1/1">\n<trk><name>${xml(name)}</name><trkseg>\n${pts.join("\n")}\n</trkseg></trk>\n</gpx>\n`;
}

export function toCsv(samples: Sample[]): string {
  return "km,lon,lat,height_m\n" + samples.map((p) => `${p.km.toFixed(3)},${wrap180(p.lng).toFixed(6)},${p.lat.toFixed(6)},${p.h ?? ""}`).join("\n") + "\n";
}

// Distance ticks: a round step giving about six to ten ticks.
export function tickStep(totalKm: number): number {
  const raw = totalKm / 8;
  const p = 10 ** Math.floor(Math.log10(Math.max(raw, 1e-6)));
  for (const m of [1, 2, 2.5, 5, 10]) if (raw <= m * p) return m * p;
  return 10 * p;
}
