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

export type Hex = GeoJSON.Feature<GeoJSON.Polygon, { n: number; label: string }>;

/** Count points in pointy-top hexagons of radius SIZE_PX / 2 at zoom z. Points far outside the box are skipped. */
export function hexbin(features: GeoJSON.Feature[], z: number, box?: [number, number, number, number], sizePx = SIZE_PX): { hexes: Hex[]; max: number; inView: number } {
  const r = sizePx / 2;
  const w = Math.sqrt(3) * r, h = 1.5 * r;
  const bins = new Map<string, { i: number; j: number; n: number }>();
  let inView = 0;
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
    const b = bins.get(k);
    if (b) b.n++;
    else bins.set(k, { i, j, n: 1 });
  }
  let max = 0;
  const hexes: Hex[] = [];
  for (const { i, j, n } of bins.values()) {
    max = Math.max(max, n);
    const cx = i * w + (j & 1 ? w / 2 : 0), cy = j * h;
    const ring: [number, number][] = [];
    for (let a = 0; a <= 6; a++) {
      const t = (Math.PI / 3) * (a % 6) + Math.PI / 6;
      ring.push(unproject(cx + r * Math.cos(t), cy + r * Math.sin(t), z));
    }
    hexes.push({ type: "Feature", properties: { n, label: n >= 1000 ? `${Math.round(n / 100) / 10}k` : String(n) }, geometry: { type: "Polygon", coordinates: [ring] } });
  }
  return { hexes, max, inView };
}
