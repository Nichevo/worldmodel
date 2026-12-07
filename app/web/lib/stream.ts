// Stream charts: growth and mix in one picture. Each year is a slice whose width is the
// total, centred on one line, and split into coloured bands for the parts (fuels, gases,
// land kinds, continents). A widening stream is growth; a band that widens or narrows
// inside it is the mix changing. Time runs down the page (like a river) or across.
//
// Drawn as one ECharts custom series (a polygon per band), so it saves as a picture and
// follows light and dark mode like every other chart. A hidden line on the year axis gives
// the hover readout: the year, the total and every part.

import type { EChartsOption, SeriesOption } from "echarts";
import { cssVar } from "@/lib/colors";
import { compact } from "@/lib/format";

export type StreamPart = { key: string; label: string; color: string; values: Map<number, number> };
export type StreamDirection = "down" | "across";
export type StreamOptions = {
  unit: string;
  fmt?: (v: number) => string; // the hover readout; default compact + unit
  direction?: StreamDirection;
  years?: number[]; // the year slices to draw; default every year any part has
  yearLabel?: (y: number) => string;
  projectedFrom?: number; // the first projected year: from there on the stream is faded and marked
  projectedLabel?: string;
};

const FONT = "system-ui, -apple-system, 'Segoe UI', sans-serif";

let measureCtx: CanvasRenderingContext2D | null = null;
function textWidth(s: string, size: number, bold = false): number {
  if (typeof document !== "undefined") {
    measureCtx ??= document.createElement("canvas").getContext("2d");
    if (measureCtx) {
      measureCtx.font = `${bold ? "600 " : ""}${size}px ${FONT}`;
      return measureCtx.measureText(s).width;
    }
  }
  return s.length * size * 0.58;
}

export function streamYears(parts: StreamPart[]): number[] {
  return [...new Set(parts.flatMap((p) => [...p.values.keys()]))].sort((a, b) => a - b);
}

// Where each band starts and ends in each year, in data units across a 0..max width scale
// with the stream centred on max/2. Negative figures (a net sink, say) cannot be a width,
// so they count as 0.
export function streamLayout(parts: StreamPart[], years: number[]) {
  const vals = parts.map((p) => years.map((y) => Math.max(0, p.values.get(y) ?? 0)));
  const totals = years.map((_, j) => vals.reduce((t, v) => t + v[j], 0));
  const max = Math.max(0, ...totals);
  const lo: number[][] = parts.map(() => []);
  const hi: number[][] = parts.map(() => []);
  years.forEach((_, j) => {
    let at = max / 2 - totals[j] / 2;
    parts.forEach((_, i) => { lo[i][j] = at; at += vals[i][j]; hi[i][j] = at; });
  });
  return { vals, totals, max, lo, hi };
}

type Label = { text: string; part: number; inside: boolean; x: number; y: number; ax: number; ay: number; side: 1 | -1 };

function niceCeil(v: number): number {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  const step = [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find((m) => m * p >= v)!;
  return step * p;
}

// Long names are cut to fit the room beside the stream.
function fit(s: string, px: number): string {
  if (textWidth(s, 11, true) <= px) return s;
  let t = s;
  while (t.length > 4 && textWidth(`${t}…`, 11, true) > px) t = t.slice(0, -1);
  return `${t.trimEnd()}…`;
}

export function streamOption(parts: StreamPart[], o: StreamOptions): EChartsOption {
  const down = (o.direction ?? "down") === "down";
  const years = o.years ?? streamYears(parts);
  const lay = streamLayout(parts, years);
  const { vals, totals } = lay;
  // A round number at the end of the width scale, with the stream centred on half of it.
  const max = niceCeil(lay.max);
  const shift = (max - lay.max) / 2;
  const lo = lay.lo.map((r) => r.map((v) => v + shift));
  const hi = lay.hi.map((r) => r.map((v) => v + shift));
  const yl = o.yearLabel ?? String;
  const fmt = o.fmt ?? ((v: number) => `${compact(v)} ${o.unit}`);
  const ink = cssVar("--ink");
  const ink2 = cssVar("--ink-2");
  const muted = cssVar("--muted");
  const surface = cssVar("--surface");
  const axisColor = cssVar("--axis");
  const grid = cssVar("--grid");

  const yearAxis = {
    type: "category" as const, data: years.map(yl), boundaryGap: false, inverse: down,
    axisLabel: { color: muted, hideOverlap: true }, axisLine: { show: false }, axisTick: { show: false },
    splitLine: { show: true, interval: (i: number) => i % Math.max(1, Math.round(years.length / 8)) === 0, lineStyle: { color: grid } },
  };
  const widthAxis = {
    type: "value" as const, min: 0, max,
    name: `${o.unit} (width of the stream)`, nameLocation: "middle" as const, nameGap: 26,
    nameTextStyle: { color: muted, fontSize: 11 },
    axisLabel: { color: muted, formatter: (v: number) => compact(v) },
    axisLine: { show: false, lineStyle: { color: axisColor } }, axisTick: { show: true, lineStyle: { color: axisColor } }, splitLine: { show: false },
  };

  // Room beside the stream for the labels that do not fit inside a band.
  const labelRoom = Math.min(200, Math.max(60, ...parts.map((p) => textWidth(p.label, 11, true))) + 24);

  const custom: SeriesOption = {
    type: "custom", name: "stream", silent: true, animation: false, data: [[0]], clip: false, z: 2,
    tooltip: { show: false },
    renderItem: (_params, api) => {
      const pt = (w: number, j: number) => api.coord(down ? [w, j] : [j, w]) as [number, number];
      const children: object[] = [];
      parts.forEach((p, i) => {
        const a = years.map((_, j) => pt(lo[i][j], j));
        const b = years.map((_, j) => pt(hi[i][j], j)).reverse();
        children.push({ type: "polygon", shape: { points: [...a, ...b] },
          style: { fill: p.color, stroke: surface, lineWidth: 1 } });
      });

      // Projected years: a see-through veil over the stream from the first projected year,
      // with a dashed line across where the figures stop being estimates.
      const pj = o.projectedFrom == null ? -1 : years.findIndex((y) => y >= o.projectedFrom!);
      if (pj > 0) {
        const left = years.slice(pj - 1).map((_, k) => pt(max / 2 - totals[pj - 1 + k] / 2, pj - 1 + k));
        const right = years.slice(pj - 1).map((_, k) => pt(max / 2 + totals[pj - 1 + k] / 2, pj - 1 + k)).reverse();
        children.push({ type: "polygon", shape: { points: [...left, ...right] }, style: { fill: surface, opacity: 0.45 } });
        const a = pt(0, pj - 1), b = pt(max, pj - 1);
        children.push({ type: "line", shape: { x1: a[0], y1: a[1], x2: b[0], y2: b[1] }, style: { stroke: ink2, lineWidth: 1, lineDash: [4, 3] } });
        children.push({ type: "text", style: { text: o.projectedLabel ?? "Projection", x: down ? b[0] : a[0] + 4, y: down ? b[1] - 4 : 44,
          align: down ? "right" : "left", verticalAlign: "bottom", fill: muted, font: `11px ${FONT}` } });
      }

      // Labels: each band at the year where it is widest on screen (later years win ties,
      // as bands are usually read at the end). Inside when the name fits, else beside the
      // stream with a short leader line.
      const labels: Label[] = [];
      parts.forEach((p, i) => {
        let best = -1, bestPx = -1;
        // Keep labels clear of the first and last slice, where they would hang off the stream.
        const endA = pt(0, 0), endB = pt(0, years.length - 1);
        const clear = (j: number) => {
          const at = pt(0, j);
          const d = down ? Math.min(Math.abs(at[1] - endA[1]), Math.abs(endB[1] - at[1])) : Math.min(Math.abs(at[0] - endA[0]), Math.abs(endB[0] - at[0]));
          return years.length < 4 || d >= (down ? 12 : 30);
        };
        years.forEach((_, j) => {
          if (!clear(j)) return;
          const px = Math.abs(down ? pt(hi[i][j], j)[0] - pt(lo[i][j], j)[0] : pt(hi[i][j], j)[1] - pt(lo[i][j], j)[1]);
          if (px >= bestPx * 0.98 && vals[i][j] > 0) { best = j; bestPx = Math.max(px, bestPx); }
        });
        if (best < 0) return;
        const mid = pt((lo[i][best] + hi[i][best]) / 2, best);
        const tw = textWidth(p.label, 11, true);
        const fits = down ? bestPx >= tw + 12 : bestPx >= 16;
        if (fits) {
          // Across, keep the whole name inside the stream's first and last slice.
          let x = mid[0];
          if (!down) { const x0 = pt(0, 0)[0] + tw / 2 + 4, x1 = pt(0, years.length - 1)[0] - tw / 2 - 4; x = Math.max(x0, Math.min(x1, x)); }
          labels.push({ text: p.label, part: i, inside: true, x, y: mid[1], ax: x, ay: mid[1], side: 1 }); return;
        }
        if (down) {
          // Beside the stream, on whichever side of the centre line the band sits.
          const side: 1 | -1 = (lo[i][best] + hi[i][best]) / 2 >= max / 2 ? 1 : -1;
          const edge = pt(side > 0 ? max / 2 + totals[best] / 2 : max / 2 - totals[best] / 2, best);
          labels.push({ text: p.label, part: i, inside: false, x: edge[0] + side * 16, y: mid[1], ax: mid[0], ay: mid[1], side });
        } else {
          // At the right-hand end, beside the last year's slice.
          const j = years.length - 1;
          const end = pt((lo[i][j] + hi[i][j]) / 2, j);
          labels.push({ text: p.label, part: i, inside: false, x: end[0] + 16, y: end[1], ax: end[0], ay: end[1], side: 1 });
        }
      });
      // Spread the outside labels on each side so they do not overlap.
      for (const side of [1, -1] as const) {
        const out = labels.filter((l) => !l.inside && l.side === side).sort((m, n) => m.y - n.y);
        for (let k = 1; k < out.length; k++) if (out[k].y - out[k - 1].y < 14) out[k].y = out[k - 1].y + 14;
        // Keep them within the plot: above the bottom of the width axis (down) or the year axis (across).
        const bottom = down ? pt(0, years.length - 1)[1] - 4 : pt(0, 0)[1];
        for (let k = out.length - 1; k >= 0; k--) {
          const limit = k === out.length - 1 ? bottom : out[k + 1].y - 14;
          if (out[k].y > limit) out[k].y = limit;
        }
      }
      for (const l of labels) {
        if (l.inside) {
          children.push({ type: "text", style: { text: l.text, x: l.x, y: l.y, align: "center", verticalAlign: "middle",
            fill: "#fff", font: `600 11px ${FONT}`, textShadowColor: "rgba(0,0,0,.45)", textShadowBlur: 2 } });
          continue;
        }
        children.push({ type: "line", shape: { x1: l.ax, y1: l.ay, x2: l.x - l.side * 3, y2: l.y }, style: { stroke: ink2, lineWidth: 0.8 } });
        const room = l.side > 0 ? api.getWidth() - l.x - 4 : l.x - 4;
        children.push({ type: "text", style: { text: fit(l.text, room), x: l.x, y: l.y, align: l.side > 0 ? "left" : "right", verticalAlign: "middle",
          fill: ink, font: `600 11px ${FONT}` } });
      }
      return { type: "group", children } as never;
    },
  };

  // An invisible line on the year axis: the axis pointer snaps to it, and the tooltip lists
  // every part for that year.
  const hover: SeriesOption = {
    type: "line", name: "Total", symbol: "none", lineStyle: { opacity: 0 }, silent: true, z: 0,
    data: years.map((_, j) => (down ? [max / 2, j] : [j, max / 2])),
  };

  return {
    backgroundColor: "transparent",
    textStyle: { fontFamily: FONT, color: ink2 },
    animation: false,
    legend: { top: 0, left: 0, icon: "roundRect", itemWidth: 12, itemHeight: 8, type: "scroll", selectedMode: false,
      data: parts.map((p) => ({ name: p.label, itemStyle: { color: p.color } })), textStyle: { color: ink2 } },
    grid: down
      ? { left: labelRoom, right: labelRoom, top: 40, bottom: 44, containLabel: false }
      : { left: 44, right: labelRoom, top: 40, bottom: 28, containLabel: false },
    xAxis: down ? widthAxis : { ...yearAxis, splitLine: { show: false } },
    yAxis: down ? yearAxis : { ...widthAxis, nameGap: 34, nameLocation: "middle" as const, axisLabel: { show: false }, axisLine: { show: false } },
    series: [
      // Empty series give the legend its colour keys (legend clicks are off: the bands are one drawing).
      ...parts.map((p) => ({ type: "line" as const, name: p.label, color: p.color, data: [] })),
      custom, hover,
    ],
    tooltip: {
      trigger: "axis", confine: true,
      axisPointer: { type: "line", axis: down ? "y" : "x", lineStyle: { color: ink2, type: "dashed" } },
      backgroundColor: surface, borderColor: cssVar("--border"), textStyle: { color: ink },
      formatter: (params: unknown) => {
        const list = (Array.isArray(params) ? params : [params]) as { dataIndex: number; seriesName: string }[];
        const h = list.find((x) => x.seriesName === "Total");
        if (!h) return "";
        const j = h.dataIndex;
        const t = totals[j];
        const rows = parts.map((p, i) => ({ p, v: vals[i][j] })).filter((r) => r.v > 0).reverse().map(({ p, v }) =>
          `<span style="display:inline-block;width:8px;height:8px;border-radius:2px;background:${p.color};margin-right:6px"></span>`
          + `${p.label}: <b>${fmt(v)}</b> <span style="opacity:.7">${t ? `${((v / t) * 100).toFixed(1)}%` : ""}</span>`);
        const proj = o.projectedFrom != null && years[j] >= o.projectedFrom ? ` <span style="opacity:.7">(${(o.projectedLabel ?? "projection").toLowerCase()})</span>` : "";
        return [`<b>${yl(years[j])}</b>${proj} · total <b>${fmt(t)}</b>`, ...rows].join("<br/>");
      },
    },
  };
}

// A good height for a stream that runs down the page: tall enough that the years breathe.
export function streamHeight(direction: StreamDirection, years: number, base = 320): number {
  return direction === "down" ? Math.max(460, Math.min(760, 220 + years * 4)) : base;
}
