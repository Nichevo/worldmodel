// The parts of a bubble chart (lib/charts.ts scatterOption and scatterChangeOption)
// that are drawn in screen space: the soft shape behind the dots, the region names
// written on the chart, the change needles and their colours. Also the sums the
// lens over a bubble chart uses (components/ScatterLens.tsx).
import type { CustomSeriesRenderItemAPI, CustomSeriesRenderItemParams, SeriesOption } from "echarts";
import { cssVar } from "@/lib/colors";

// A drawn point in data units: across, up, its colour group (or undefined).
export type Drawn = { x: number; y: number; group?: number };
type Px = [number, number];

// Countries named on every bubble chart unless the panel says otherwise.
export const KEY_COUNTRIES = ["NZL", "AUS", "GBR", "USA", "CHN", "IND"];

// The convex hull of a set of points (monotone chain), in drawing order.
export function hull(points: Px[]): Px[] {
  const p = points.slice().sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  if (p.length < 3) return p;
  const cross = (o: Px, a: Px, b: Px) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const lo: Px[] = [], up: Px[] = [];
  for (const q of p) { while (lo.length >= 2 && cross(lo[lo.length - 2], lo[lo.length - 1], q) <= 0) lo.pop(); lo.push(q); }
  for (let i = p.length - 1; i >= 0; i--) {
    const q = p[i];
    while (up.length >= 2 && cross(up[up.length - 2], up[up.length - 1], q) <= 0) up.pop();
    up.push(q);
  }
  up.pop(); lo.pop();
  return lo.concat(up);
}

// A rounded outline around the points, pushed `pad` pixels out from their middle.
export function blobPath(points: Px[], pad: number): string {
  const h = hull(points);
  if (h.length < 3) return "";
  const cx = h.reduce((s, q) => s + q[0], 0) / h.length, cy = h.reduce((s, q) => s + q[1], 0) / h.length;
  const e = h.map(([x, y]): Px => { const dx = x - cx, dy = y - cy, l = Math.hypot(dx, dy) || 1; return [x + (dx / l) * pad, y + (dy / l) * pad]; });
  const mid = (a: Px, b: Px): Px => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
  const f = (v: number) => v.toFixed(1);
  const start = mid(e[e.length - 1], e[0]);
  let d = `M${f(start[0])},${f(start[1])}`;
  e.forEach((a, i) => { const m = mid(a, e[(i + 1) % e.length]); d += ` Q${f(a[0])},${f(a[1])} ${f(m[0])},${f(m[1])}`; });
  return `${d}Z`;
}

const coords = (api: CustomSeriesRenderItemAPI, pts: Drawn[]): Px[] => pts.map((p) => api.coord([p.x, p.y]) as Px);

// The soft shape behind the dots: one round all of them, or one per colour group.
export function shapeSeries(pts: Drawn[], mode: "one" | "each" | "none", colorOf: (g: number) => string, focus: number | null): SeriesOption[] {
  if (mode === "none" && focus === null) return [];
  if (!pts.length) return [];
  const sets: { pts: Drawn[]; fill: string; opacity: number; stroke?: string }[] = [];
  if (mode === "one") sets.push({ pts, fill: cssVar("--surface-2"), opacity: 1 });
  const groups = [...new Set(pts.map((p) => p.group).filter((g): g is number => g !== undefined))];
  for (const g of groups) {
    if (mode !== "each" && g !== focus) continue;
    const c = colorOf(g);
    sets.push({ pts: pts.filter((p) => p.group === g), fill: c, opacity: mode === "each" ? 0.07 : 0.1, stroke: c });
  }
  return [{
    type: "custom", id: "shape", silent: true, z: 0, animation: false, clip: true, tooltip: { show: false },
    data: [[pts[0].x, pts[0].y]],
    renderItem: (_params: CustomSeriesRenderItemParams, api: CustomSeriesRenderItemAPI) => ({
      type: "group",
      children: sets.map((s) => ({ type: "path", shape: { pathData: blobPath(coords(api, s.pts), s.stroke ? 16 : 26) },
        style: { fill: s.fill, opacity: s.opacity, stroke: s.stroke ?? "none", lineWidth: 1, strokeOpacity: 0.35 } })),
    }),
  } as SeriesOption];
}

// Each colour group's name written on the chart above its dots (Africa-style groups
// whose dots sit lowest get theirs underneath), with a dotted underline. Clicking a
// name picks that group out (the click arrives with the name "region:<group>").
export function regionLabelSeries(pts: Drawn[], names: string[], colorOf: (g: number) => string, focus: number | null): SeriesOption[] {
  const groups = names.map((_, g) => g).filter((g) => pts.some((p) => p.group === g));
  if (!groups.length || groups.length > 8) return [];
  const ink = cssVar("--surface");
  const font = `bold 15px ${cssVar("--serif") || "Georgia, serif"}`;
  let laid: { g: number; x: number; y: number; w: number }[] = [];
  const layout = (api: CustomSeriesRenderItemAPI) => {
    const all = pts.map((p) => ({ px: api.coord([p.x, p.y]) as Px, g: p.group }));
    const ys = all.map((a) => a.px[1]);
    const top = Math.min(...ys), bottom = Math.max(...ys);
    const out = groups.map((g) => {
      const mine = all.filter((a) => a.g === g);
      const xs = mine.map((a) => a.px[0]).sort((a, b) => a - b);
      const mx = xs[Math.floor(xs.length / 2)];
      const near = all.filter((a) => Math.abs(a.px[0] - mx) < 45).map((a) => a.px[1]);
      // Underneath when the group's middle is in the lower third of the cloud.
      const myMid = mine.map((a) => a.px[1]).sort((a, b) => a - b)[Math.floor(mine.length / 2)];
      const below = myMid > top + (bottom - top) * 0.66;
      const y = below ? Math.max(...near) + 30 : Math.min(...near) - 16;
      return { g, x: mx, y, w: names[g].length * 8.6 };
    }).sort((a, b) => a.x - b.x);
    // Push apart names that would overlap: the later one moves up a line.
    for (let i = 1; i < out.length; i++) {
      for (let k = 0; k < 8; k++) {
        const b = out[i];
        const hit = out.slice(0, i).find((a) => Math.abs(a.y - b.y) < 20 && Math.abs(a.x - b.x) < (a.w + b.w) / 2 + 10);
        if (!hit) break;
        b.y = hit.y - 21;
      }
    }
    return out;
  };
  return [{
    type: "custom", id: "regions", z: 4, animation: false, clip: false, tooltip: { show: false },
    data: groups.map((g) => ({ name: `region:${g}`, value: [pts.find((p) => p.group === g)!.x, pts.find((p) => p.group === g)!.y] })),
    renderItem: (params: CustomSeriesRenderItemParams, api: CustomSeriesRenderItemAPI) => {
      if (params.dataIndex === 0) laid = layout(api);
      const l = laid.find((a) => a.g === groups[params.dataIndex]);
      if (!l) return null;
      const c = colorOf(l.g);
      const dim = focus !== null && focus !== l.g;
      return {
        type: "group", cursor: "pointer",
        children: [
          { type: "text", style: { text: names[l.g], x: l.x, y: l.y, align: "center", verticalAlign: "bottom", font, fill: c,
            stroke: ink, lineWidth: 4, opacity: dim ? 0.35 : 1 } },
          { type: "line", shape: { x1: l.x - l.w / 2, y1: l.y + 2, x2: l.x + l.w / 2, y2: l.y + 2 },
            style: { stroke: c, lineWidth: 1, lineDash: [2, 2], opacity: dim ? 0.35 : 1 } },
        ],
      };
    },
  } as SeriesOption];
}

// Change needles: which way each country moved, as a colour.
export type Direction = "y" | "x" | "b";
export function directionColors(): { upY: string; downY: string; upX: string; downX: string; good: string; bothUp: string; bothDown: string; bad: string } {
  return {
    upY: cssVar("--cont-africa"), downY: cssVar("--div-pos-3"), upX: cssVar("--good"), downX: cssVar("--bad"),
    good: cssVar("--good"), bothUp: cssVar("--cont-africa"), bothDown: cssVar("--div-pos-3"), bad: cssVar("--bad"),
  };
}
export function directionColor(dx: number, dy: number, dir: Direction): string {
  const c = directionColors();
  if (dir === "y") return dy > 0 ? c.upY : c.downY;
  if (dir === "x") return dx > 0 ? c.upX : c.downX;
  return dx > 0 && dy <= 0 ? c.good : dx > 0 ? c.bothUp : dy <= 0 ? c.bothDown : c.bad;
}
// The key under a change chart, in words.
export function directionKey(dir: Direction, xName: string, yName: string, from: number): { color: string; label: string }[] {
  const c = directionColors();
  const lc = (s: string) => s.charAt(0).toLowerCase() + s.slice(1);
  if (dir === "y") return [{ color: c.upY, label: `${yName} higher than in ${from}` }, { color: c.downY, label: `${yName} lower than in ${from}` }];
  if (dir === "x") return [{ color: c.upX, label: `${xName} higher than in ${from}` }, { color: c.downX, label: `${xName} lower than in ${from}` }];
  return [
    { color: c.good, label: `${xName} up, ${lc(yName)} down` }, { color: c.bothUp, label: "both up" },
    { color: c.bothDown, label: "both down" }, { color: c.bad, label: `${xName} down, ${lc(yName)} up` },
  ];
}

// The change needles: thin where a country started, ending in a dot where it is now.
export function needleSeries(lines: { x0: number; y0: number; x: number; y: number; color: string; dim: boolean }[]): SeriesOption {
  return {
    type: "custom", id: "needles", silent: true, z: 1, clip: true, tooltip: { show: false }, animationDurationUpdate: 300,
    data: lines.map((l) => [l.x, l.y, l.x0, l.y0]),
    encode: { x: [0, 2], y: [1, 3] },
    renderItem: (params: CustomSeriesRenderItemParams, api: CustomSeriesRenderItemAPI) => {
      const l = lines[params.dataIndex];
      const [ax, ay] = api.coord([l.x0, l.y0]) as Px;
      const [bx, by] = api.coord([l.x, l.y]) as Px;
      const len = Math.hypot(bx - ax, by - ay) || 1;
      const nx = (-(by - ay) / len) * 1.8, ny = ((bx - ax) / len) * 1.8;
      return { type: "polygon", shape: { points: [[ax, ay], [bx + nx, by + ny], [bx - nx, by - ny]] },
        style: { fill: l.color, opacity: l.dim ? 0.15 : 0.9 } };
    },
  } as SeriesOption;
}

// A change as a short percentage ("+74%", "−28%"), or in points when it started at zero or below.
export function changeText(from: number, to: number): string {
  if (from > 0 && to >= 0) {
    const v = Math.round((to / from - 1) * 100);
    return `${v > 0 ? "+" : v < 0 ? "−" : "±"}${Math.abs(v)}%`;
  }
  const d = to - from;
  return `${d > 0 ? "+" : d < 0 ? "−" : "±"}${Math.abs(d).toPrecision(2)}`;
}
