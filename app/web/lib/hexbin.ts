// Hexagons for crowded dot layers (Settings > Map: Hexagons for crowded layers): the points in view counted in
// hexagons about SIZE_PX across on screen, worked out in Web Mercator pixels at the map's zoom so the
// hexagons look regular wherever they are. Each hexagon is a polygon with its count.

const SIZE_PX = 26;
const TILE = 512;

function project(lon: number, lat: number, z: number): [number, number] {
  const s = TILE * 2 ** z;
  const x = ((lon + 180) / 360) * s; // lon may run past 180: the hexagons stay on the copy of the world in view
  const sin = Math.sin((Math.max(-85, Math.min(85, lat)) * Math.PI) / 180);
  const y = (0.5 - Math.log((1 + sin) / (1 - sin)) / (4 * Math.PI)) * s;
  return [x, y];
}

function unproject(x: number, y: number, z: number): [number, number] {
  const s = TILE * 2 ** z;
  const lon = (x / s) * 360 - 180;
  const n = Math.PI - (2 * Math.PI * y) / s;
  return [lon, (180 / Math.PI) * Math.atan(0.5 * (Math.exp(n) - Math.exp(-n)))];
}

export type Hex = GeoJSON.Feature<GeoJSON.Polygon, { n: number; count: number; label: string; t?: number }>;

// What a hexagon shows: how many dots (the default), or their figure added up, the biggest or the average
// (a city's people, a plant's MW, a quake's magnitude). n is what it is shaded by; label what it says.
export type HexValue = { prop: string; how: "sum" | "max" | "mean"; decimals?: number };

// 1234 -> "1.2k", 3400000 -> "3.4M"; small figures with their decimals (magnitude 6.1).
export function shortNumber(v: number, decimals = 0): string {
  const a = Math.abs(v);
  const cut = (x: number) => String(Math.round(x * 10) / 10);
  if (a >= 1e12) return `${cut(v / 1e12)}T`;
  if (a >= 1e9) return `${cut(v / 1e9)}B`;
  if (a >= 1e6) return `${cut(v / 1e6)}M`;
  if (a >= 1e4) return `${Math.round(v / 1e3)}k`;
  if (a >= 1e3) return `${cut(v / 1e3)}k`;
  return v.toFixed(a < 100 ? Math.min(decimals, 2) : 0);
}

/** Count points in pointy-top hexagons of radius SIZE_PX / 2 at zoom z. Points far outside the box are skipped. */
export function hexbin(features: GeoJSON.Feature[], z: number, box?: [number, number, number, number], sizePx = SIZE_PX,
  value?: HexValue): { hexes: Hex[]; max: number; inView: number; withValue: number } {
  const r = sizePx / 2;
  const w = Math.sqrt(3) * r, h = 1.5 * r;
  const bins = new Map<string, { i: number; j: number; n: number; s: number; mx: number; c: number }>();
  let inView = 0, withValue = 0;
  for (const f of features) {
    const g = f.geometry;
    if (!g || g.type !== "Point") continue;
    let [lon] = g.coordinates as [number, number];
    const lat = (g.coordinates as [number, number])[1];
    if (box) {
      // the map's unwrapped view (west may be past 180 on a Pacific-centred map): the point's copy in it
      const [W, S, E, N] = box;
      while (lon < W) lon += 360;
      while (lon >= W + 360) lon -= 360;
      if (lon > E || lat < S || lat > N) continue;
    }
    inView++;
    const [x, y] = project(lon, lat, z);
    // nearest hexagon centre on the offset grid
    let j = Math.round(y / h);
    let i = Math.round((x - (j & 1 ? w / 2 : 0)) / w);
    let best = Infinity, bi = i, bj = j;
    for (let dj = -1; dj <= 1; dj++) {
      for (let di = -1; di <= 1; di++) {
        const jj = j + dj, ii = i + di;
        const cx = ii * w + (jj & 1 ? w / 2 : 0), cy = jj * h;
        const d = (cx - x) ** 2 + (cy - y) ** 2;
        if (d < best) { best = d; bi = ii; bj = jj; }
      }
    }
    i = bi; j = bj;
    const k = `${i},${j}`;
    let b = bins.get(k);
    if (!b) { b = { i, j, n: 0, s: 0, mx: -Infinity, c: 0 }; bins.set(k, b); }
    b.n++;
    if (value) {
      const raw = (f.properties ?? {})[value.prop];
      const v = typeof raw === "number" ? raw : typeof raw === "string" && raw.trim() !== "" ? Number(raw) : NaN;
      if (Number.isFinite(v)) { b.s += v; b.mx = Math.max(b.mx, v); b.c++; withValue++; }
    }
  }
  let max = 0;
  const hexes: Hex[] = [];
  for (const { i, j, n: count, s, mx, c } of bins.values()) {
    // by figure: hexagons whose dots have no figure are left out (rather than drawn as 0)
    const n = !value ? count : !c ? NaN : value.how === "max" ? mx : value.how === "mean" ? s / c : s;
    if (!Number.isFinite(n)) continue;
    max = Math.max(max, n);
    const cx = i * w + (j & 1 ? w / 2 : 0), cy = j * h;
    const ring: [number, number][] = [];
    for (let a = 0; a <= 6; a++) {
      const t = (Math.PI / 3) * (a % 6) + Math.PI / 6;
      ring.push(unproject(cx + r * Math.cos(t), cy + r * Math.sin(t), z));
    }
    const label = value ? shortNumber(n, value.decimals ?? 0) : n >= 1000 ? `${Math.round(n / 100) / 10}k` : String(n);
    hexes.push({ type: "Feature", properties: { n, count, label }, geometry: { type: "Polygon", coordinates: [ring] } });
  }
  return { hexes, max, inView, withValue };
}

// One unit for every hexagon in view (millions, thousands...), named once in the map key instead of an "M" on
// each hexagon, and short labels: whole numbers from 10 up, one decimal below. t (0-1) is how dark it is drawn:
// by how much of the biggest (counts and totals) or from the smallest to the biggest (biggest / average figures).
export const HEX_UNITS: [number, string][] = [[1e12, "trillions"], [1e9, "billions"], [1e6, "millions"], [1e3, "thousands"]];
export function scaleHexes(hexes: Hex[], o: { fromMin?: boolean; decimals?: number } = {}): { unit: string } {
  const vals = hexes.map((h) => h.properties.n);
  if (!vals.length) return { unit: "" };
  const max = Math.max(...vals), min = Math.min(...vals);
  // the unit that keeps the biggest under a thousand, as long as most hexagons are still 0.1 or more of it
  const sorted = [...vals].sort((a, b) => a - b);
  const mid = sorted[Math.floor(sorted.length / 2)];
  let div = 1, unit = "";
  for (const [d, w] of HEX_UNITS) {
    if (max >= d && mid >= d / 10) { div = d; unit = w; break; }
  }
  const lo = o.fromMin ? min : 0;
  const span = Math.max(max - lo, 1e-9);
  for (const h of hexes) {
    const v = h.properties.n / div;
    const a = Math.abs(v);
    h.properties.label = a >= 10 ? Math.round(v).toLocaleString("en")
      : div > 1 ? (Math.round(v * 10) / 10).toString()
      : v.toFixed(Math.min(o.decimals ?? 0, 2));
    if (div > 1 && h.properties.label === "0") h.properties.label = "<0.1";
    h.properties.t = Math.sqrt(Math.max(0, (h.properties.n - lo) / span));
  }
  return { unit };
}
