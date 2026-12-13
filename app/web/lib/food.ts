// Land > Who grows the most: calls, number formats and the two bubble layouts (over a Pacific-centred
// map, or grouped by region). Every food (or kind of farm animal) is one bubble, placed with the country
// that produces the most of it.

import { get } from "@/lib/api";

export type FoodKind = "crop" | "animal" | "made" | "live" | "all";
export type FoodPer = "total" | "person";
export type FoodTop = { id: string; value: number; total: number };
export type FoodItem = { id: string; name: string; family: string; kind: string; year: number; world: number; count: number;
  top: FoodTop[]; home: { rank: number; value: number; total: number } | null };
export type FoodLeaders = { kind: FoodKind; per: FoodPer; year: number | null; years: number[]; unit: string; per_unit: string | null;
  home: string; items: FoodItem[]; families: Record<string, { name: string; colour: string; kind: string }>;
  countries: Record<string, { name: string; region: string }>; source: string };
export type FoodPodium = { home: string; name: string;
  rows: { id: string; name: string; kind: string; family: string; year: number; rank: number; value: number; share: number; unit: string }[] };
export type FoodHistory = { id: string; name: string; family: string; kind: string; unit: string;
  years: { year: number; world: number; leader: string; leader_share: number | null; home: number | null; home_rank: number | null }[];
  runs: { id: string; from: number; to: number }[]; countries: Record<string, { name: string; region: string }> };

export const food = {
  leaders: (kind: FoodKind, year: number | null, per: FoodPer) =>
    get<FoodLeaders>("/food/leaders", { kind, year: year ?? undefined, per }),
  podium: () => get<FoodPodium>("/food/podium"),
  item: (id: string, live: boolean) => get<FoodHistory>(`/food/item/${encodeURIComponent(id)}`, { live: live ? "true" : undefined }),
};

const sig = (v: number) => (v >= 100 ? v.toFixed(0) : v >= 10 ? v.toFixed(1) : v.toFixed(2));

// Tonnes as t, kt or Mt; animal counts as thousand, million or billion; per person figures plainly.
export function amount(v: number, unit: string, perPerson = false): string {
  if (perPerson) {
    const what = unit === "head" ? "per person" : "t per person";
    if (v >= 0.01) return `${+v.toPrecision(2)} ${what}`;
    return unit === "head" ? `${+(v * 1000).toPrecision(2)} per 1,000 people` : `${+(v * 1000).toPrecision(2)} kg per person`;
  }
  if (unit === "head") {
    if (v >= 1e9) return `${sig(v / 1e9)} billion`;
    if (v >= 1e6) return `${sig(v / 1e6)} million`;
    if (v >= 1e3) return `${sig(v / 1e3)} thousand`;
    return `${Math.round(v)}`;
  }
  if (v >= 1e6) return `${sig(v / 1e6)} Mt`;
  if (v >= 1e3) return `${sig(v / 1e3)} kt`;
  return `${Math.round(v)} t`;
}

// ---- Layout pieces ----

export type Bubble = { item: FoodItem; iso: string; size: number; r: number; x: number; y: number };
export type Cluster = { iso: string; bubbles: Bubble[]; r: number; x: number; y: number; empty: boolean; total: number };
export type Layout = { box: [number, number, number, number]; px: number; bubbles: Bubble[]; clusters: Cluster[];
  regions: { name: string; x: number; y: number; r: number }[]; labels: { iso: string; x: number; y: number; size: number }[] };

type Circle = { r: number; x: number; y: number };

// Front-chain style packing: each circle (largest first) goes to the spot touching two placed circles
// that is closest to the middle. Returns the radius of the whole pack, centred on 0,0.
export function pack(cs: Circle[]): number {
  cs.sort((a, b) => b.r - a.r);
  const placed: Circle[] = [];
  for (const c of cs) {
    if (!placed.length) { c.x = 0; c.y = 0; }
    else if (placed.length === 1) { c.x = placed[0].r + c.r; c.y = 0; }
    else {
      let best: [number, number] | null = null, bd = Infinity;
      for (let i = 0; i < placed.length; i++) for (let j = i + 1; j < placed.length; j++) {
        const a = placed[i], b = placed[j], da = a.r + c.r, db = b.r + c.r, dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy);
        if (d > da + db || d < Math.abs(da - db) || d === 0) continue;
        const a2 = (da * da - db * db + d * d) / (2 * d), h = Math.sqrt(Math.max(0, da * da - a2 * a2));
        const px = a.x + a2 * dx / d, py = a.y + a2 * dy / d;
        for (const s of [1, -1]) {
          const x = px - s * h * dy / d, y = py + s * h * dx / d, q = x * x + y * y;
          if (q >= bd) continue;
          if (placed.every((o) => Math.hypot(o.x - x, o.y - y) >= o.r + c.r - 1e-6)) { bd = q; best = [x, y]; }
        }
      }
      best ??= [placed.reduce((m, o) => Math.max(m, Math.hypot(o.x, o.y) + o.r), 0) + c.r, 0];
      c.x = best[0]; c.y = best[1];
    }
    placed.push(c);
  }
  let mx = 0, my = 0, w = 0;
  for (const c of placed) { mx += c.x * c.r * c.r; my += c.y * c.r * c.r; w += c.r * c.r; }
  mx /= w || 1; my /= w || 1;
  let R = 0;
  for (const c of placed) { c.x -= mx; c.y -= my; R = Math.max(R, Math.hypot(c.x, c.y) + c.r); }
  return R;
}

// Bubbles grouped by the country that leads each item. size = the figure the area stands for.
export function clustersFor(items: FoodItem[], sizeOf: (i: FoodItem) => number, home: string): { clusters: Cluster[]; maxR: number } {
  const by = new Map<string, Bubble[]>();
  for (const item of items) {
    const lead = item.top[0];
    if (!lead) continue;
    const size = Math.max(0, sizeOf(item));
    const list = by.get(lead.id) ?? [];
    list.push({ item, iso: lead.id, size, r: Math.sqrt(size), x: 0, y: 0 });
    by.set(lead.id, list);
  }
  let maxR = 0;
  for (const bs of by.values()) for (const b of bs) maxR = Math.max(maxR, b.r);
  maxR ||= 1;
  const clusters: Cluster[] = [];
  for (const [iso, bs] of by) {
    for (const b of bs) b.r = Math.max(b.r, maxR / 70);
    clusters.push({ iso, bubbles: bs, r: 0, x: 0, y: 0, empty: false, total: bs.reduce((s, b) => s + b.item.top[0].total, 0) });
  }
  if (!by.has(home)) clusters.push({ iso: home, bubbles: [], r: maxR / 12, x: 0, y: 0, empty: true, total: 0 });
  return { clusters, maxR };
}

const ANCHORS: Record<string, [number, number]> = {
  Europe: [0.1, 0.28], Africa: [0.17, 0.74], Asia: [0.42, 0.42], Oceania: [0.56, 0.86],
  "North and Central America": [0.78, 0.3], "South America": [0.86, 0.76], Other: [0.5, 0.08],
};

// Countries packed inside their region, regions laid out roughly where they sit on a Pacific-centred map.
export function regionLayout(clusters: Cluster[], maxR: number, regionOf: (iso: string) => string): Layout {
  const groups = new Map<string, Cluster[]>();
  for (const c of clusters) {
    if (!c.empty) c.r = pack(c.bubbles) + maxR / 25;
    const name = ANCHORS[regionOf(c.iso)] ? regionOf(c.iso) : "Other";
    groups.set(name, [...(groups.get(name) ?? []), c]);
  }
  const regs = [...groups].map(([name, cs]) => ({ name, cs, r: pack(cs) + maxR / 6, x: 0, y: 0 }));
  const L = Math.sqrt(regs.reduce((s, g) => s + g.r * g.r, 0)) * 1.25;
  const aim = (g: { name: string }) => [ANCHORS[g.name][0] * L * 1.6, ANCHORS[g.name][1] * L];
  for (const g of regs) [g.x, g.y] = aim(g);
  for (let it = 0; it < 300; it++) {
    for (let i = 0; i < regs.length; i++) for (let j = i + 1; j < regs.length; j++) {
      const a = regs[i], b = regs[j];
      let dx = b.x - a.x, dy = b.y - a.y;
      const d = Math.hypot(dx, dy) || 1, need = a.r + b.r + maxR / 4;
      if (d < need) { const m = (need - d) / 2; dx /= d; dy /= d; a.x -= dx * m; a.y -= dy * m; b.x += dx * m; b.y += dy * m; }
    }
    for (const g of regs) { const [ax, ay] = aim(g); g.x += (ax - g.x) * 0.02; g.y += (ay - g.y) * 0.02; }
  }
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const g of regs) { x0 = Math.min(x0, g.x - g.r); x1 = Math.max(x1, g.x + g.r); y0 = Math.min(y0, g.y - g.r * 1.12); y1 = Math.max(y1, g.y + g.r); }
  const W = x1 - x0 || 1, H = y1 - y0 || 1;
  const bubbles: Bubble[] = [], out: Cluster[] = [];
  for (const g of regs) for (const c of g.cs) {
    c.x += g.x; c.y += g.y;
    for (const b of c.bubbles) { b.x += c.x; b.y += c.y; bubbles.push(b); }
    out.push(c);
  }
  return { box: [x0 - W * 0.01, y0 - H * 0.02, W * 1.02, H * 1.04], px: W / 900, bubbles, clusters: out,
    regions: regs.map((g) => ({ name: g.name, x: g.x, y: g.y, r: g.r })),
    labels: out.map((c) => ({ iso: c.iso, x: c.x, y: c.y - c.r, size: c.r })) };
}

// ---- The map: Pacific-centred, cut at 25°W, plain degrees (x = longitude east of the cut, y = 82 - latitude) ----

export const MAP_CUT = -25;
export const MAP_BOX: [number, number, number, number] = [-6, -6, 372, 152];
type Ring = [number, number][];
export type MapCountry = { iso: string; d: string; points: [number, number][]; centre: [number, number] };

function projectRing(ring: number[][]): Ring {
  const pts: Ring = ring.map(([lon, lat]) => [((lon - MAP_CUT) % 360 + 360) % 360, 82 - lat]);
  const xs = pts.map((p) => p[0]);
  if (Math.max(...xs) - Math.min(...xs) > 180) for (const p of pts) if (p[0] < 180) p[0] += 360;
  return pts;
}
const ringArea = (r: Ring) => Math.abs(r.reduce((s, p, i) => { const q = r[(i + 1) % r.length]; return s + p[0] * q[1] - q[0] * p[1]; }, 0)) / 2;
function inside(r: Ring, x: number, y: number): boolean {
  let c = false;
  for (let i = 0, j = r.length - 1; i < r.length; j = i++) {
    const [xi, yi] = r[i], [xj, yj] = r[j];
    if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) c = !c;
  }
  return c;
}
const pathOf = (r: Ring) => `M${r.map((p) => `${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join("L")}Z`;

// Every country's outline on the map, and for each a spread of points inside its main land (parts at least
// 15% the size of its biggest), nearest the middle first, for bubbles to sit on.
export function mapCountries(fc: GeoJSON.FeatureCollection): MapCountry[] {
  const out: MapCountry[] = [];
  for (const f of fc.features) {
    const iso = (f.properties as { iso3?: string } | null)?.iso3;
    const g = f.geometry;
    if (!iso || !g || (g.type !== "Polygon" && g.type !== "MultiPolygon")) continue;
    const polys = (g.type === "Polygon" ? [g.coordinates] : g.coordinates).map((p) => projectRing(p[0] as number[][])).filter((r) => r.length > 2);
    if (!polys.length) continue;
    const d = polys.filter((r) => ringArea(r) > 0.02).map(pathOf).join("");
    let parts = polys.map((r) => ({ r, a: ringArea(r) })).filter((p) => p.a > 0.05);
    if (iso === "USA") parts = parts.filter((p) => p.r.every(([, y]) => y > 30)); // lower 48 (Alaska and Hawaii left out)
    const big = Math.max(0, ...parts.map((p) => p.a));
    const keep = parts.filter((p) => p.a >= 0.15 * big);
    const area = keep.reduce((s, p) => s + p.a, 0);
    const step = Math.max(0.6, Math.sqrt(area / 45));
    const points: [number, number][] = [];
    for (const { r } of keep) {
      const xs = r.map((p) => p[0]), ys = r.map((p) => p[1]);
      for (let y = Math.min(...ys) + step / 2; y < Math.max(...ys); y += step)
        for (let x = Math.min(...xs) + step / 2; x < Math.max(...xs); x += step) if (inside(r, x, y)) points.push([x, y]);
    }
    if (!points.length && keep.length) {
      const r = keep.sort((a, b) => b.a - a.a)[0].r;
      points.push([r.reduce((s, p) => s + p[0], 0) / r.length, r.reduce((s, p) => s + p[1], 0) / r.length]);
    }
    if (!points.length) continue;
    const cx = points.reduce((s, p) => s + p[0], 0) / points.length, cy = points.reduce((s, p) => s + p[1], 0) / points.length;
    points.sort((a, b) => Math.hypot(a[0] - cx, a[1] - cy) - Math.hypot(b[0] - cx, b[1] - cy));
    const prev = out.find((c) => c.iso === iso);
    if (prev) { prev.d += d; continue; }
    out.push({ iso, d, points, centre: [cx, cy] });
  }
  return out;
}

const FALLBACK: Record<string, [number, number]> = {
  Europe: [40, 32], Africa: [45, 80], Asia: [110, 45], Oceania: [170, 110], "North and Central America": [255, 40], "South America": [290, 100],
};

// Each bubble pulled to a point inside its country's land (biggest nearest the middle), then pushed apart.
export function mapLayout(clusters: Cluster[], shapes: Map<string, MapCountry>, regionOf: (iso: string) => string): Layout {
  const all = clusters.flatMap((c) => c.bubbles);
  const area = all.reduce((s, b) => s + Math.PI * b.r * b.r, 0);
  const s = Math.sqrt(0.13 * 360 * 140 / (area || 1));
  type Node = { b: Bubble; c: Cluster; r: number; tx: number; ty: number; x: number; y: number; mx: number; my: number };
  const nodes: Node[] = [];
  const centres = new Map<string, [number, number]>();
  for (const c of clusters) {
    const shape = shapes.get(c.iso);
    const P = shape?.points.length ? shape.points : [FALLBACK[regionOf(c.iso)] ?? [180, 70]];
    const [mx, my] = shape?.centre ?? P[0];
    centres.set(c.iso, [mx, my]);
    const bs = [...c.bubbles].sort((a, b) => b.r - a.r), n = bs.length;
    bs.forEach((b, k) => {
      const q = P[n <= P.length ? Math.floor(k * P.length / n) : k % P.length];
      nodes.push({ b, c, r: b.r * s, tx: q[0], ty: q[1], x: q[0] + (k % 3 - 1) * 0.05, y: q[1] + ((k + 1) % 3 - 1) * 0.05, mx, my });
    });
  }
  for (let it = 0; it < 320; it++) {
    for (let i = 0; i < nodes.length; i++) for (let j = i + 1; j < nodes.length; j++) {
      const a = nodes[i], b = nodes[j];
      let dx = b.x - a.x, dy = b.y - a.y;
      const need = a.r + b.r + (a.c === b.c ? 0.12 : 0.5);
      if (Math.abs(dx) > need || Math.abs(dy) > need) continue;
      const d = Math.hypot(dx, dy) || 0.01;
      if (d < need) {
        const m = need - d, wa = b.r * b.r / (a.r * a.r + b.r * b.r), wb = 1 - wa;
        dx /= d; dy /= d; a.x -= dx * m * wa; a.y -= dy * m * wa; b.x += dx * m * wb; b.y += dy * m * wb;
      }
    }
    const k = it < 200 ? 0.06 : 0.03;
    for (const nd of nodes) {
      nd.x += (nd.tx - nd.x) * k + (nd.mx - nd.x) * 0.01;
      nd.y += (nd.ty - nd.y) * k + (nd.my - nd.y) * 0.01;
      nd.x = Math.max(nd.r - 5, Math.min(365 - nd.r, nd.x));
      nd.y = Math.max(nd.r - 4, Math.min(146 - nd.r, nd.y));
    }
  }
  for (const nd of nodes) { nd.b.x = nd.x; nd.b.y = nd.y; nd.b.r = nd.r; }
  const labels = clusters.map((c) => {
    const mine = nodes.filter((nd) => nd.c === c);
    const [mx, my] = centres.get(c.iso)!;
    if (!mine.length) return { iso: c.iso, x: mx, y: my - 1.5, size: 0 };
    let top = Infinity, sx = 0, w = 0;
    for (const nd of mine) { top = Math.min(top, nd.y - nd.r); sx += nd.x * nd.r * nd.r; w += nd.r * nd.r; }
    return { iso: c.iso, x: sx / w, y: top, size: Math.sqrt(w) };
  });
  return { box: MAP_BOX, px: 360 / 900, bubbles: all, clusters, regions: [], labels };
}
