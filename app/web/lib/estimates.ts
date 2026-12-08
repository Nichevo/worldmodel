// Our estimates: values the build works out itself where a source has none (status "I"; rules in
// the contract's estimates.py). One look everywhere, so they never pass for sourced figures:
//   lines   dotted, with hollow dots on the estimated years
//   bars    hatched, dotted edge
//   maps    hatched over the colour
//   numbers "≈ 34.6" in italics with a small "est." tag; hovering says how it was made
// Settings > Look of charts "Show our estimates" hides them everywhere (the API leaves them out);
// each chart also has its own switch.

export const EST_DOTS: number[] = [1.5, 5]; // ECharts lineStyle.type: dash and gap lengths
export const EST_TAG = "<span style='font-size:10px;font-weight:600;border:1px solid currentColor;border-radius:3px;padding:0 3px;opacity:.85'>est.</span>";
export const EST_TITLE = "Our estimate: the source has no value here";

export function isEstimate(r: { status?: string | null } | null | undefined): boolean {
  return r?.status === "I";
}

// "≈ " before an estimated value's text.
export function estText(text: string, status?: string | null): string {
  return status === "I" ? `≈ ${text}` : text;
}

type Pt = [number, number, boolean]; // year, value, ours

// Split one line's points (sorted by year, projections left out) into the solid line, with a break
// (null) on each estimated year, and the dotted line: each run of estimates with the sourced years
// on either side, so the dots join the line. Points in the dotted line carry their own symbol: a
// hollow dot on our estimates, none on the sourced ends.
export function estimateRuns(pts: Pt[]): {
  solid: [number, number | null][];
  dotted: ({ value: [number, number]; symbol: string; symbolSize: number } | [number, null])[];
} {
  const sorted = [...pts].sort((a, b) => a[0] - b[0]);
  const solid: [number, number | null][] = sorted.map(([x, v, ours]) => [x, ours ? null : v]);
  const dotted: ({ value: [number, number]; symbol: string; symbolSize: number } | [number, null])[] = [];
  const point = (x: number, v: number, ours: boolean) => ({ value: [x, v] as [number, number], symbol: ours ? "emptyCircle" : "none", symbolSize: ours ? 7 : 0 });
  for (let i = 0; i < sorted.length; i++) {
    if (!sorted[i][2]) continue;
    const start = i;
    while (i + 1 < sorted.length && sorted[i + 1][2]) i++;
    if (dotted.length) dotted.push([sorted[start][0] - 0.5, null]); // keep separate runs apart
    if (start > 0) dotted.push(point(sorted[start - 1][0], sorted[start - 1][1], false));
    for (let k = start; k <= i; k++) dotted.push(point(sorted[k][0], sorted[k][1], true));
    if (i + 1 < sorted.length) dotted.push(point(sorted[i + 1][0], sorted[i + 1][1], false));
  }
  return { solid, dotted };
}

// Diagonal hatching in a colour, as an ECharts pattern fill (bars) or a canvas (maps).
const patterns = new Map<string, HTMLCanvasElement>();

export function hatchCanvas(color: string, size = 8): HTMLCanvasElement | null {
  if (typeof document === "undefined") return null;
  const key = `${color}|${size}`;
  const have = patterns.get(key);
  if (have) return have;
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const g = c.getContext("2d");
  if (!g) return null;
  g.globalAlpha = 0.55;
  g.fillStyle = color;
  g.fillRect(0, 0, size, size);
  g.globalAlpha = 1;
  g.strokeStyle = "rgba(255,255,255,0.75)";
  g.lineWidth = size / 4;
  g.beginPath();
  for (const o of [-size, 0, size]) {
    g.moveTo(o, size);
    g.lineTo(o + size, 0);
  }
  g.stroke();
  patterns.set(key, c);
  return c;
}

export function estimatePattern(color: string): string | { image: HTMLCanvasElement; repeat: "repeat" } {
  const c = hatchCanvas(color);
  return c ? { image: c, repeat: "repeat" } : color;
}

// White diagonal lines on a clear ground, for a map layer drawn over the countries' colours
// (MapLibre fill-pattern image, drawn at twice the pixel size).
export function estimateHatchImage(size = 16): { width: number; height: number; data: Uint8Array } | null {
  if (typeof document === "undefined") return null;
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const g = c.getContext("2d");
  if (!g) return null;
  g.strokeStyle = "rgba(255,255,255,0.85)";
  g.lineWidth = size / 6;
  g.beginPath();
  for (const o of [-size, 0, size]) {
    g.moveTo(o, size);
    g.lineTo(o + size, 0);
  }
  g.stroke();
  const d = g.getImageData(0, 0, size, size);
  return { width: size, height: size, data: new Uint8Array(d.data.buffer) };
}
