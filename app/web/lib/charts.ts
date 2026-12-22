// ECharts option builders. Sourced values are solid; the source's projections are
// dashed (lines) or faded (bars), so forecasts never pass for data; our estimates
// (status I) are dotted with hollow dots (lines) or hatched (bars): see lib/estimates.ts.

import { px, xLabel, xTick } from "@/lib/period";
import type { EChartsOption, SeriesOption } from "echarts";
import type { SeriesRow } from "@/lib/api";
import { cssVar, seriesColor } from "@/lib/colors";
import { compact, formatValue } from "@/lib/format";
import { entityColors, look, shortValue } from "@/lib/look";
import { EST_DOTS, estimatePattern, estimateRuns, EST_TAG } from "@/lib/estimates";
import { changeText, directionColor, needleSeries, regionLabelSeries, shapeSeries, type Direction, type Drawn } from "@/lib/scatter";

export type Named = { id: string; name: string };

// Long year charts (1950-2100 and the like) get a zoom slider under the x axis, so a stretch can be looked at
// closely; drag its ends, or reset it by dragging them back. Shorter charts are left as they are.
export const SLIDER_YEARS = 40;

export function withYearSlider(o: EChartsOption, years: [number, number] | null): EChartsOption {
  if (!years || years[1] - years[0] < SLIDER_YEARS) return o;
  return {
    ...o,
    grid: { ...(o.grid as object), bottom: 40 },
    dataZoom: [
      { type: "slider" as const, xAxisIndex: 0, filterMode: "none" as const, height: 18, bottom: 6, brushSelect: false,
        labelFormatter: (v: number) => String(Math.round(v)), borderColor: cssVar("--border"), textStyle: { color: cssVar("--muted") } },
      { type: "inside" as const, xAxisIndex: 0, filterMode: "none" as const, zoomOnMouseWheel: "shift" as const, moveOnMouseWheel: false },
    ],
  };
}

export function chrome(): EChartsOption {
  const ink2 = cssVar("--ink-2");
  const muted = cssVar("--muted");
  return {
    backgroundColor: "transparent",
    textStyle: { fontFamily: "system-ui, -apple-system, 'Segoe UI', sans-serif", color: ink2 },
    grid: { left: 8, right: 16, top: 36, bottom: 8, containLabel: true },
    xAxis: {
      type: "value",
      min: "dataMin",
      max: "dataMax",
      axisLabel: { color: muted, formatter: (v: number) => xTick(v), hideOverlap: true },
      axisLine: { lineStyle: { color: cssVar("--axis") } },
      splitLine: { show: false },
    },
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "line", lineStyle: { color: cssVar("--axis") } },
      backgroundColor: cssVar("--surface"),
      borderColor: cssVar("--border"),
      textStyle: { color: cssVar("--ink") },
    },
  };
}

function yAxis(unit: string): EChartsOption["yAxis"] {
  return {
    type: "value",
    scale: unit !== "persons" && !unit.includes("dollars"),
    axisLabel: { color: cssVar("--muted"), formatter: (v: number) => compact(v) },
    splitLine: { lineStyle: { color: cssVar("--grid") } },
    name: unit === "percent" ? "%" : unit,
    nameTextStyle: { color: cssVar("--muted"), align: "left" },
  };
}

function esc(t: string): string {
  return t.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] as string);
}

function tooltipFormatter(labels: Map<string, string>, fmt: Map<string, (v: number) => string>, how?: Map<string, string>) {
  return (params: unknown) => {
    const list = (Array.isArray(params) ? params : [params]) as {
      seriesId: string; seriesName: string; value: [number, number | null]; color: string;
    }[];
    if (!list.length) return "";
    const year = list[0].value[0];
    const seen = new Set<string>();
    const notes: string[] = [];
    const lines = list
      .filter((p) => {
        if (p.seriesId?.startsWith("sure-band")) return false; // the shaded range between sources
        if (p.value?.[1] == null) return false; // a break in the solid line where our estimate stands
        if (seen.has(p.seriesName)) return false;
        // our estimate's dotted line also holds the sourced years at its ends: those count as sourced
        if (p.seriesId.endsWith(":I") && !how?.has(`${p.seriesName}|${year}`)) return false;
        seen.add(p.seriesName);
        return true;
      })
      .map((p) => {
        const proj = p.seriesId.endsWith(":P") ? " <span style='opacity:.7'>(projection)</span>" : "";
        const ours = p.seriesId.endsWith(":I");
        const v = fmt.get(p.seriesName)?.(p.value[1] as number) ?? p.value[1];
        if (ours) notes.push(how?.get(`${p.seriesName}|${year}`) ?? "");
        return `<span style="display:inline-block;width:8px;height:8px;border-radius:2px;background:${p.color};margin-right:6px"></span>` +
          `${labels.get(p.seriesName) ?? p.seriesName}: <b>${ours ? "≈ " : ""}${v}</b>${proj}${ours ? ` ${EST_TAG}` : ""}`;
      });
    const told = [...new Set(notes.filter(Boolean))];
    return [`<b>${xLabel(year)}</b>`, ...lines, ...told.map((t) => `<span style='display:inline-block;max-width:320px;white-space:normal;opacity:.8;font-size:11px'>${esc(t)}</span>`)].join("<br/>");
  };
}

export function lineOption(rows: SeriesRow[], entities: Named[], unit: string, decimals: number): EChartsOption {
  return linesOption([{ id: "", name: "", unit, decimals, rows }], entities);
}

// One indicator's rows for a multi-line chart.
export type Layer = { id: string; name: string; unit: string; decimals: number; rows: SeriesRow[] };

// A line per entity and indicator. Indicators in the first layer's unit share
// the left axis; one other unit gets a right axis (callers keep it to two units).
// Each series is named "entity|indicator" so hover can find its entity.
// The range between a country's sources, shaded behind its line (Settings > How sure: Range
// between sources on charts): an invisible lower edge with the gap stacked on top of it. Only
// years where the sources are more than a hair apart are drawn, so solid figures stay clean.
export function sureBands(ranges: { id: string; years: [number, number, number, string][] }[], colors: string[]): SeriesOption[] {
  const out: SeriesOption[] = [];
  ranges.forEach((r, i) => {
    const ys = r.years.filter(([, lo, hi]) => hi > lo);
    if (!ys.some(([, , , m]) => m !== "solid")) return;
    const common = { type: "line" as const, stack: `sure-band-${r.id}`, symbol: "none", silent: true, z: 1,
      lineStyle: { opacity: 0 }, emphasis: { disabled: true }, connectNulls: false };
    out.push({ ...common, id: `sure-band-${r.id}-lo`, name: `sure-band-${r.id}-lo`, data: ys.map(([y, lo]) => [y, lo]) });
    out.push({ ...common, id: `sure-band-${r.id}-gap`, name: `sure-band-${r.id}-gap`, data: ys.map(([y, lo, hi]) => [y, hi - lo]),
      areaStyle: { color: colors[i] ?? cssVar("--muted"), opacity: 0.16 } });
  });
  return out;
}

export function linesOption(layers: Layer[], entities: Named[]): EChartsOption {
  const multi = layers.length > 1;
  const units = [...new Set(layers.map((l) => l.unit))].slice(0, 2);
  const series: SeriesOption[] = [];
  const labels = new Map<string, string>();
  const fmt = new Map<string, (v: number) => string>();
  // One indicator: each entity keeps its own colour (NZ, Australia, the UK and the US always the same).
  const fixed = multi ? null : entityColors(entities.map((e) => e.id));
  let n = 0;
  let projFrom: number | null = null, lastYear = -Infinity;
  const ends: { key: string; text: string }[] = [];
  const how = new Map<string, string>(); // "entity|indicator|year" -> how our estimate was made
  for (const [ei, e] of entities.entries()) {
    for (const l of layers) {
      const key = `${e.id}|${l.id}`;
      labels.set(key, multi ? (entities.length > 1 ? `${e.name} · ${l.name}` : l.name) : e.name);
      fmt.set(key, (v) => formatValue(v, l.unit, l.decimals));
      const pts = l.rows.filter((r) => r.entity_id === e.id);
      const est = pts.filter((p) => p.status !== "P").map((p) => [px(p.period), p.value]);
      // Our estimates: a break in the solid line, drawn dotted with hollow dots in its own series.
      const ours = estimateRuns(pts.filter((p) => p.status !== "P").map((p) => [px(p.period), p.value, p.status === "I"] as [number, number, boolean]));
      for (const p of pts) if (p.status === "I") how.set(`${key}|${px(p.period)}`, p.how || "Our estimate.");
      const solid = ours.solid;
      const projRows = pts.filter((p) => p.status === "P");
      // Start the dashed line at the last estimate so the two parts join.
      const proj = projRows.length && est.length ? [est[est.length - 1], ...projRows.map((p) => [px(p.period), p.value])]
        : projRows.map((p) => [px(p.period), p.value]);
      if (projRows.length) projFrom = Math.min(projFrom ?? Infinity, est.length ? est[est.length - 1][0] : px(projRows[0].period));
      for (const p of pts) lastYear = Math.max(lastYear, px(p.period));
      const color = fixed ? fixed[ei] : seriesColor(n);
      n++;
      const base = { type: "line" as const, name: key, showSymbol: false, symbolSize: 8, color,
        yAxisIndex: Math.max(0, units.indexOf(l.unit)), emphasis: { focus: "series" as const } };
      // The line's name and latest value at its end (Settings > Look of charts), in place of a legend.
      const last = proj.length ? proj[proj.length - 1] : est[est.length - 1];
      const text = last ? `${labels.get(key)}  ${shortValue(last[1], l.unit, l.decimals)}` : "";
      const endLabel = { show: true, formatter: () => text, color, fontSize: 11, fontWeight: 600 as const, distance: 6 };
      const labelled = (isLast: boolean) => (look.endLabels && isLast && text ? { endLabel, labelLayout: { moveOverlap: "shiftY" as const } } : {});
      series.push({ ...base, id: `${key}:E`, data: solid, lineStyle: { width: 2 }, ...labelled(!proj.length) });
      if (ours.dotted.length) series.push({ ...base, id: `${key}:I`, data: ours.dotted, showSymbol: true, z: 3,
        lineStyle: { width: 2, type: EST_DOTS, cap: "round" as const }, itemStyle: { color, borderWidth: 1.8 } });
      if (proj.length) series.push({ ...base, id: `${key}:P`, data: proj, lineStyle: { width: 2, type: "dashed" }, ...labelled(true) });
      if (text) ends.push({ key, text });
    }
  }
  const base = chrome();
  const endLabels = look.endLabels && ends.length > 0 && ends.length <= 12;
  const legend = n > 1 && !endLabels;
  const right = units.length > 1 ? { ...(yAxis(units[1]) as object), position: "right", splitLine: { show: false },
    nameTextStyle: { color: cssVar("--muted"), align: "right" } } : null;
  // Room on the right for the longest end label.
  const room = endLabels ? Math.min(220, 14 + Math.max(...ends.map((e) => e.text.length)) * 6.6) : 16;
  // Projected years sit on a faint band, so they never pass for data.
  if (projFrom !== null && lastYear > projFrom && series.length) {
    const first = series[0] as { markArea?: object };
    first.markArea = { silent: true, itemStyle: { color: cssVar("--proj-band") },
      label: { show: true, position: "insideTop", color: cssVar("--muted"), fontSize: 10, formatter: "projection" },
      data: [[{ xAxis: projFrom }, { xAxis: lastYear }]] };
  }
  return {
    ...base,
    grid: { ...(base.grid as object), top: legend ? 60 : 36, right: room + (right ? 40 : 0) },
    legend: legend ? {
      top: 0, left: 0, icon: "roundRect", itemWidth: 12, itemHeight: 8, type: "scroll",
      textStyle: { color: cssVar("--ink-2") }, formatter: (key: string) => labels.get(key) ?? key,
    } : undefined,
    yAxis: (right ? [yAxis(units[0]), right] : yAxis(units[0])) as EChartsOption["yAxis"],
    series,
    tooltip: { ...(chrome().tooltip as object), formatter: tooltipFormatter(labels, fmt, how) },
  };
}

export function barOption(rows: SeriesRow[], entity: Named, unit: string, decimals: number): EChartsOption {
  const color = entityColors([entity.id])[0];
  const names = new Map([[entity.id, entity.name]]);
  // Values on the bars (Settings > Look of charts): every bar when there are few, else the latest
  // estimate and the highest and lowest, so the numbers never crowd.
  const est = rows.filter((r) => r.status === "E");
  const few = rows.length <= 24;
  const hatch = estimatePattern(color);
  const keyBars = new Set<SeriesRow>();
  if (est.length) {
    keyBars.add(est[est.length - 1]);
    keyBars.add(est.reduce((a, b) => (b.value > a.value ? b : a)));
    keyBars.add(est.reduce((a, b) => (b.value < a.value ? b : a)));
  }
  const data = rows.map((r) => ({
    value: [px(r.period), r.value],
    itemStyle: r.status === "I"
      ? { color: hatch, borderColor: color, borderWidth: 1, borderType: "dotted" as const, borderRadius: r.value >= 0 ? [3, 3, 0, 0] : [0, 0, 3, 3] }
      : { color, opacity: r.status === "P" ? 0.4 : 1, borderRadius: r.value >= 0 ? [3, 3, 0, 0] : [0, 0, 3, 3] },
    label: { show: look.values && (few || keyBars.has(r)), position: r.value >= 0 ? "top" as const : "bottom" as const,
      formatter: () => (r.status === "I" ? "≈ " : "") + shortValue(r.value, unit, decimals), fontSize: 10, color: cssVar("--ink-2") },
  }));
  return {
    ...chrome(),
    yAxis: { ...(yAxis(unit) as object), scale: false },
    series: [{ type: "bar", id: `${entity.id}:E`, name: entity.id, data, barMaxWidth: 10 }],
    tooltip: {
      ...(chrome().tooltip as object),
      axisPointer: { type: "shadow" },
      formatter: (params: unknown) => {
        const p = (Array.isArray(params) ? params[0] : params) as { value: [number, number]; dataIndex: number };
        const r = rows[p.dataIndex];
        if (r?.status === "I") return `<b>${p.value[0]}</b><br/>${names.get(entity.id)}: <b>≈ ${formatValue(p.value[1], unit, decimals)}</b> ${EST_TAG}` +
          `<br/><span style='display:inline-block;max-width:320px;white-space:normal;opacity:.8;font-size:11px'>${esc(r.how || "Our estimate.")}</span>`;
        return `<b>${p.value[0]}</b><br/>${names.get(entity.id)}: <b>${formatValue(p.value[1], unit, decimals)}</b>` +
          (r?.status === "P" ? " (projection)" : "");
      },
    },
  };
}

export function pyramidOption(groups: { age: string; male?: number; female?: number }[], maleLabel = "Male", femaleLabel = "Female"): EChartsOption {
  const ages = groups.map((g) => g.age);
  const male = groups.map((g) => -(g.male ?? 0));
  const female = groups.map((g) => g.female ?? 0);
  const max = Math.max(...male.map(Math.abs), ...female, 1);
  const muted = cssVar("--muted");
  return {
    backgroundColor: "transparent",
    textStyle: { fontFamily: "system-ui, -apple-system, 'Segoe UI', sans-serif", color: cssVar("--ink-2") },
    grid: { left: 8, right: 16, top: 30, bottom: 8, containLabel: true },
    legend: { top: 0, left: 0, icon: "roundRect", itemWidth: 12, itemHeight: 8, textStyle: { color: cssVar("--ink-2") } },
    xAxis: {
      type: "value", min: -max, max,
      axisLabel: { color: muted, formatter: (v: number) => compact(Math.abs(v)) },
      splitLine: { lineStyle: { color: cssVar("--grid") } },
    },
    yAxis: { type: "category", data: ages, axisTick: { show: false }, axisLabel: { color: muted, fontSize: 10 },
      axisLine: { lineStyle: { color: cssVar("--axis") } } },
    tooltip: {
      trigger: "axis", axisPointer: { type: "shadow" },
      backgroundColor: cssVar("--surface"), borderColor: cssVar("--border"), textStyle: { color: cssVar("--ink") },
      formatter: (params: unknown) => {
        const list = params as { dataIndex: number }[];
        const g = groups[list[0].dataIndex];
        return `<b>Age ${g.age}</b><br/>${maleLabel}: ${formatValue(g.male, "persons")}<br/>${femaleLabel}: ${formatValue(g.female, "persons")}`;
      },
    },
    series: [
      { name: maleLabel, type: "bar", stack: "p", data: male, color: seriesColor(0), barCategoryGap: "12%", itemStyle: { borderRadius: [3, 0, 0, 3] } },
      { name: femaleLabel, type: "bar", stack: "p", data: female, color: seriesColor(1), itemStyle: { borderRadius: [0, 3, 3, 0] } },
    ],
  };
}

export type PyramidSide = { label: string; groups: { age: string; male?: number; female?: number }[] };

// A population pyramid, men left and women right, with an optional second pyramid
// drawn as an outline over the first so the two shapes compare directly. Shares
// of each population's own total by default, so countries of any size compare.
export function pyramidCompareOption(base: PyramidSide, overlay: PyramidSide | null, absolute: boolean): EChartsOption {
  const ages = base.groups.map((g) => g.age);
  const scaled = (side: PyramidSide) => {
    const total = side.groups.reduce((t, g) => t + (g.male ?? 0) + (g.female ?? 0), 0) || 1;
    const k = absolute ? 1 : 100 / total;
    const at = new Map(side.groups.map((g) => [g.age, g]));
    return {
      male: ages.map((a) => -((at.get(a)?.male ?? 0) * k)),
      female: ages.map((a) => (at.get(a)?.female ?? 0) * k),
    };
  };
  const a = scaled(base);
  const b = overlay ? scaled(overlay) : null;
  const max = Math.max(1e-9, ...a.male.map(Math.abs), ...a.female, ...(b ? [...b.male.map(Math.abs), ...b.female] : []));
  const fmt = (v: number) => (absolute ? formatValue(Math.abs(v), "persons") : `${Math.abs(v).toFixed(1)}%`);
  const muted = cssVar("--muted");
  const ink = cssVar("--ink");
  const outline = { color: "transparent", borderColor: ink, borderWidth: 1.5 };
  const series: SeriesOption[] = [
    { name: base.label, type: "bar", stack: "base", data: a.male, color: seriesColor(0), barCategoryGap: "12%", itemStyle: { borderRadius: [3, 0, 0, 3] } },
    { name: base.label, type: "bar", stack: "base", data: a.female, color: seriesColor(1), itemStyle: { borderRadius: [0, 3, 3, 0] } },
  ];
  if (b && overlay) {
    series.push(
      { name: overlay.label, type: "bar", stack: "overlay", data: b.male, barGap: "-100%", itemStyle: outline, color: ink, z: 3 },
      { name: overlay.label, type: "bar", stack: "overlay", data: b.female, barGap: "-100%", itemStyle: outline, color: ink, z: 3 },
    );
  }
  return {
    backgroundColor: "transparent",
    textStyle: { fontFamily: "system-ui, -apple-system, 'Segoe UI', sans-serif", color: cssVar("--ink-2") },
    grid: { left: 8, right: 16, top: 34, bottom: 8, containLabel: true },
    legend: {
      top: 0, left: 0, icon: "roundRect", itemWidth: 12, itemHeight: 8, textStyle: { color: cssVar("--ink-2") },
      data: [base.label, ...(overlay ? [{ name: overlay.label, itemStyle: { color: "transparent", borderColor: ink, borderWidth: 1.5 } }] : [])],
    },
    graphic: [
      { type: "text", right: 16, top: 2, style: { text: "Men ◂  ▸ Women", fill: muted, fontSize: 11 } },
    ],
    xAxis: {
      type: "value", min: -max, max,
      axisLabel: { color: muted, formatter: (v: number) => (absolute ? compact(Math.abs(v)) : `${Math.abs(v)}%`) },
      splitLine: { lineStyle: { color: cssVar("--grid") } },
    },
    yAxis: { type: "category", data: ages, axisTick: { show: false }, axisLabel: { color: muted, fontSize: 10 },
      axisLine: { lineStyle: { color: cssVar("--axis") } } },
    tooltip: {
      trigger: "axis", axisPointer: { type: "shadow" },
      backgroundColor: cssVar("--surface"), borderColor: cssVar("--border"), textStyle: { color: ink },
      formatter: (params: unknown) => {
        const i = (params as { dataIndex: number }[])[0].dataIndex;
        const line = (label: string, s: { male: number[]; female: number[] }) =>
          `${label}: men <b>${fmt(s.male[i])}</b>, women <b>${fmt(s.female[i])}</b>`;
        return [`<b>Age ${ages[i]}</b>`, line(base.label, a), ...(b && overlay ? [line(overlay.label, b)] : [])].join("<br/>");
      },
    },
    series,
  };
}

export type ScatterPoint = { id: string; name: string; x: number; y: number; size?: number; proj: boolean; group?: number };
export type Axis = { name: string; unit: string; decimals: number; log: boolean };
// How dots are coloured and labelled. grouped: dots carry a group index (one
// colour each; dots without one are grey), else only selected countries get colour.
// trim: fit each axis to the bulk of the countries; the few far outside it are
// drawn as triangles on the edge, with their real values in the tooltip.
// hold: fixed axis ranges (while playing through the years); step: the time between
// years when playing, so dots glide the whole way from one year to the next.
// colorOf: a group's colour (default the series colours); groupNames: written on the chart
// when there are eight or fewer; focus: the group picked out (others faded); shape: the soft
// shape behind the dots (lib/scatter.ts).
export type ScatterStyle = { grouped: boolean; labelled: Set<string>; trim: boolean; hold?: { x: Extent; y: Extent } | null; step?: number;
  colorOf?: (group: number) => string; groupNames?: string[]; focus?: number | null; shape?: "one" | "each" | "none" };
export type Extent = [number, number];

// The ranges the dots are drawn over (outliers held to the fence when trimming).
export function scatterExtent(points: ScatterPoint[], logX: boolean, logY: boolean, trim: boolean): { x: Extent; y: Extent } | null {
  if (!points.length) return null;
  const one = (v: number[], log: boolean): Extent => {
    const f = trim ? outlierFence(v, log) : null;
    const c = f ? v.map((x) => Math.min(f[1], Math.max(f[0], x))) : v;
    return [Math.min(...c), Math.max(...c)];
  };
  return { x: one(points.map((p) => p.x), logX), y: one(points.map((p) => p.y), logY) };
}

// An extent widened to round numbers, with its tick step: powers of ten on a log
// axis, else steps of 1, 2 or 5 times a power of ten.
function niceExtent([lo, hi]: Extent, log: boolean): { min: number; max: number; interval?: number } {
  if (log) return { min: 10 ** Math.floor(Math.log10(lo)), max: 10 ** Math.ceil(Math.log10(hi)) };
  const span = hi - lo || Math.abs(hi) || 1;
  const mag = 10 ** Math.floor(Math.log10(span / 5));
  const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => span / s <= 6) ?? 10 * mag;
  return { min: Math.floor(lo / step) * step, max: Math.ceil(hi / step) * step, interval: step };
}

// The range outside which values count as outliers: 3 interquartile ranges
// beyond the quartiles (on the log scale for a log axis). Null when nothing is out.
export function outlierFence(values: number[], log: boolean): [number, number] | null {
  const v = values.map((x) => (log ? Math.log10(x) : x)).sort((a, b) => a - b);
  if (v.length < 8) return null;
  const q = (f: number) => v[Math.floor(f * (v.length - 1))];
  const iqr = q(0.75) - q(0.25);
  let lo = q(0.25) - 3 * iqr, hi = q(0.75) + 3 * iqr;
  if (v[0] >= lo && v[v.length - 1] <= hi) return null;
  lo = Math.max(lo, v[0]);
  hi = Math.min(hi, v[v.length - 1]);
  return log ? [10 ** lo, 10 ** hi] : [lo, hi];
}

// One axis of a bubble chart: log or plain, dotted grid lines, values written short; the
// up axis is named at its top ("↑ name"), the across one under its end ("name →").
function scatterAxis(a: Axis, dim: "x" | "y", f: [number, number] | null, hold?: Extent | null) {
  // null (not left out) so a chart updated in place lets go of the held range
  const held = hold ? niceExtent(hold, a.log) : ({ min: null, max: null, interval: null } as unknown as { min?: number });
  const name = f ? `${a.name} (outliers at the edge)` : a.name;
  return {
    type: a.log ? ("log" as const) : ("value" as const), scale: true, ...held,
    name: dim === "x" ? `${name} →` : `↑ ${name}`,
    nameLocation: dim === "x" ? ("end" as const) : ("end" as const), nameGap: dim === "x" ? 0 : 12,
    nameTextStyle: dim === "x"
      ? { color: cssVar("--ink-2"), align: "right" as const, verticalAlign: "top" as const, padding: [22, 0, 0, 0] }
      : { color: cssVar("--ink-2"), align: "left" as const },
    axisLabel: { color: cssVar("--muted"), formatter: (v: number) => compact(v) },
    axisLine: { show: false },
    axisTick: { show: false },
    splitLine: { lineStyle: { color: cssVar("--axis"), type: [1, 4] as number[] } },
  };
}

// One dot per country: x and y from two indicators, optionally sized by a
// third (area proportional to the value). Selected countries keep their
// selection colour (or get a dark ring when colour shows groups) and a label.
// Projections are faded.
export function scatterOption(points: ScatterPoint[], x: Axis, y: Axis, size: Axis | null,
  selection: string[], style: ScatterStyle): EChartsOption {
  const max = size ? Math.max(0, ...points.map((p) => p.size ?? 0)) : 0;
  const radius = (v?: number) => (size ? (max > 0 && v && v > 0 ? 4 + 40 * Math.sqrt(v / max) : 4) : 9);
  const grey = cssVar("--ink-2");
  const ink = cssVar("--ink");
  const surface = cssVar("--surface");
  const groupColor = style.colorOf ?? seriesColor;
  const focus = style.focus ?? null;
  const fx = style.trim ? outlierFence(points.map((p) => p.x), x.log) : null;
  const fy = style.trim ? outlierFence(points.map((p) => p.y), y.log) : null;
  const clamp = (v: number, f: [number, number] | null) => (f ? Math.min(f[1], Math.max(f[0], v)) : v);
  const data = points
    // Unselected first and big bubbles first, so small and selected dots stay on top.
    .sort((a, b) => (+selection.includes(a.id) - +selection.includes(b.id)) || ((b.size ?? 0) - (a.size ?? 0)))
    .map((p) => {
      const i = selection.indexOf(p.id);
      const on = i >= 0;
      const color = style.grouped ? (p.group !== undefined ? groupColor(p.group) : grey) : on ? seriesColor(i) : grey;
      const strong = on || (style.grouped && p.group !== undefined);
      const faded = focus !== null && p.group !== focus && !on;
      const ring = on && style.grouped;
      const px = clamp(p.x, fx), py = clamp(p.y, fy);
      const out = px !== p.x || py !== p.y;
      return {
        // Drawn at the clamped position; the real values ride along for the tooltip.
        name: p.id, value: [px, py, p.size ?? null, p.x, p.y],
        symbol: out ? "triangle" : "circle",
        symbolRotate: out ? (py > p.y ? 180 : px < p.x ? -90 : px > p.x ? 90 : 0) : 0,
        symbolSize: radius(p.size),
        itemStyle: {
          color, opacity: (faded ? 0.15 : strong ? 0.9 : 0.45) * (p.proj ? 0.6 : 1),
          borderColor: ring ? ink : surface, borderWidth: ring ? 2 : 1.2,
        },
        label: { show: on || style.labelled.has(p.id), formatter: p.name, position: "right" as const,
          color: cssVar("--ink-2"), fontSize: 11, fontWeight: on ? ("bold" as const) : ("normal" as const) },
      };
    });
  const names = new Map(points.map((p) => [p.id, p.name]));
  // Where the dots are drawn (outliers held to the edge), for the shape and region names.
  const drawn: Drawn[] = points.map((p) => ({ x: clamp(p.x, fx), y: clamp(p.y, fy), group: p.group }));
  const base = chrome();
  return {
    ...base,
    grid: { left: 8, right: 24, top: 36, bottom: 36, containLabel: true },
    xAxis: scatterAxis(x, "x", fx, style.hold?.x),
    yAxis: scatterAxis(y, "y", fy, style.hold?.y),
    // A fixed id, so each new year updates the drawn dots (which glide to their
    // new places) instead of replacing the series and fading every dot in again.
    series: [{ type: "scatter", id: "dots", data,
      // Hover is drawn by ECharts' own emphasis state (also set from other
      // panels via dispatchAction), so hovering never rebuilds the chart.
      emphasis: { focus: "none", scale: false, itemStyle: { borderColor: ink, borderWidth: 2 }, label: { show: true } },
      // Playing: a steady glide lasting the whole step, so motion never stops between years.
      animationDurationUpdate: style.step ? style.step : 300,
      animationEasingUpdate: style.step ? "linear" : "cubicOut",
      labelLayout: { hideOverlap: true } },
      ...(style.grouped ? shapeSeries(drawn, style.shape ?? "one", groupColor, focus) : shapeSeries(drawn, style.shape === "each" ? "one" : style.shape ?? "one", groupColor, null)),
      ...(style.grouped && style.groupNames ? regionLabelSeries(drawn, style.groupNames, groupColor, focus) : [])],
    tooltip: {
      ...(base.tooltip as object), trigger: "item",
      formatter: (p: unknown) => {
        const { name, value } = p as { name: string; value: [number, number, number | null, number, number] };
        const lines = [`<b>${names.get(name) ?? name}</b>`, `${x.name}: ${formatValue(value[3], x.unit, x.decimals)}`,
          `${y.name}: ${formatValue(value[4], y.unit, y.decimals)}`];
        if (size && value[2] !== null) lines.push(`${size.name}: ${formatValue(value[2], size.unit, size.decimals)}`);
        return lines.join("<br/>");
      },
    },
  };
}

// The change view of a bubble chart: each country a needle from where it was in one
// year (x0, y0) to where it is in the other (x, y), coloured by which way it moved
// (dir: the up figure, the across figure, or both). The end dots carry hover, clicks
// and the tooltip; selected countries are ringed and named.
export type ChangePoint = { id: string; name: string; x0: number; y0: number; x: number; y: number; proj: boolean; group?: number };
export function scatterChangeOption(points: ChangePoint[], x: Axis, y: Axis, from: number, to: number, selection: string[],
  style: { dir: Direction; labelled: Set<string>; grouped: boolean; colorOf?: (g: number) => string; groupNames?: string[];
    focus?: number | null; shape?: "one" | "each" | "none" }): EChartsOption {
  const ink = cssVar("--ink");
  const surface = cssVar("--surface");
  const focus = style.focus ?? null;
  const groupColor = style.colorOf ?? seriesColor;
  const dim = (p: ChangePoint) => focus !== null && p.group !== focus && !selection.includes(p.id);
  const lines = points.map((p) => ({ x0: p.x0, y0: p.y0, x: p.x, y: p.y, dim: dim(p),
    color: directionColor(p.x - p.x0, p.y - p.y0, style.dir) }));
  const data = points.map((p) => {
    const on = selection.includes(p.id);
    return {
      name: p.id, value: [p.x, p.y, null, p.x, p.y, p.x0, p.y0],
      symbolSize: on ? 8 : 5,
      itemStyle: { color: ink, opacity: (dim(p) ? 0.2 : 0.85) * (p.proj ? 0.6 : 1), borderColor: on ? ink : surface, borderWidth: on ? 2 : 0.8 },
      label: { show: on || style.labelled.has(p.id), formatter: p.name, position: "right" as const,
        color: cssVar("--ink-2"), fontSize: 11, fontWeight: on ? ("bold" as const) : ("normal" as const) },
    };
  });
  const both: Drawn[] = points.flatMap((p) => [{ x: p.x, y: p.y, group: p.group }, { x: p.x0, y: p.y0, group: p.group }]);
  const names = new Map(points.map((p) => [p.id, p.name]));
  const base = chrome();
  return {
    ...base,
    grid: { left: 8, right: 24, top: 36, bottom: 36, containLabel: true },
    xAxis: scatterAxis(x, "x", null),
    yAxis: scatterAxis(y, "y", null),
    series: [
      { type: "scatter", id: "dots", data, z: 3,
        emphasis: { focus: "none", scale: false, itemStyle: { borderColor: ink, borderWidth: 2 }, label: { show: true } },
        animationDurationUpdate: 300, labelLayout: { hideOverlap: true } },
      needleSeries(lines),
      ...shapeSeries(both, style.grouped ? style.shape ?? "one" : style.shape === "each" ? "one" : style.shape ?? "one", groupColor, style.grouped ? focus : null),
      ...(style.grouped && style.groupNames ? regionLabelSeries(both, style.groupNames, groupColor, focus) : []),
    ],
    tooltip: {
      ...(base.tooltip as object), trigger: "item",
      formatter: (p: unknown) => {
        const { name, value } = p as { name: string; value: number[] };
        const [, , , vx, vy, vx0, vy0] = value;
        return [`<b>${names.get(name) ?? name}</b>, ${from} → ${to}`,
          `${x.name}: ${formatValue(vx0, x.unit, x.decimals)} → <b>${formatValue(vx, x.unit, x.decimals)}</b> (${changeText(vx0, vx)})`,
          `${y.name}: ${formatValue(vy0, y.unit, y.decimals)} → <b>${formatValue(vy, y.unit, y.decimals)}</b> (${changeText(vy0, vy)})`].join("<br/>");
      },
    },
  };
}

// A popup's small chart: the country against its region and the world, with
// projections dashed and a rule at the year shown.
export type MiniLine = { label: string; points: [number, number, string][] };
export function miniOption(lines: MiniLine[], unit: string, decimals: number, year: number): EChartsOption {
  const series: SeriesOption[] = [];
  const fmt = new Map<string, (v: number) => string>();
  const labels = new Map<string, string>();
  lines.forEach((l, n) => {
    if (!l.points.length) return;
    const key = `${n}`;
    labels.set(key, l.label);
    fmt.set(key, (v) => formatValue(v, unit, decimals));
    const est = l.points.filter((p) => p[2] === "E").map((p) => [p[0], p[1]]);
    const proj = l.points.filter((p) => p[2] === "P").map((p) => [p[0], p[1]]);
    const color = n === 0 ? seriesColor(0) : n === 1 ? seriesColor(1) : cssVar("--muted");
    const base = { type: "line" as const, name: key, showSymbol: false, color, lineStyle: { width: n === 0 ? 2 : 1.5 } };
    series.push({ ...base, id: `${key}:E`, data: est });
    if (proj.length) series.push({ ...base, id: `${key}:P`, data: est.length ? [est[est.length - 1], ...proj] : proj,
      lineStyle: { ...base.lineStyle, type: "dashed" } });
  });
  series.push({ type: "line", id: "year", data: [], silent: true, markLine: { symbol: "none", silent: true, animation: false,
    label: { show: false }, lineStyle: { color: cssVar("--axis"), type: "solid", width: 1 }, data: [{ xAxis: year }] } });
  const base = chrome();
  return {
    ...base,
    animation: false,
    grid: { left: 2, right: 6, top: 8, bottom: 2, containLabel: true },
    xAxis: { ...(base.xAxis as object), axisLabel: { color: cssVar("--muted"), fontSize: 9, formatter: (v: number) => String(v) } },
    yAxis: { ...(yAxis(unit) as object), name: "", axisLabel: { color: cssVar("--muted"), fontSize: 9, formatter: (v: number) => compact(v) } },
    series,
    tooltip: { ...(base.tooltip as object), confine: true, formatter: tooltipFormatter(labels, fmt) },
  };
}

// A tiny inline SVG trend line for map tooltips: the values up to the year shown,
// with a dot on that year.
export function sparklineSvg(years: number[], values: (number | null)[], upTo: number, color: string, span = 30): string {
  const pts: [number, number][] = [];
  years.forEach((y, i) => { if (y <= upTo && y > upTo - span && values[i] !== null) pts.push([y, values[i] as number]); });
  if (pts.length < 2) return "";
  const w = 140, h = 34, pad = 3;
  const x0 = pts[0][0], x1 = pts[pts.length - 1][0];
  const vs = pts.map((p) => p[1]);
  const lo = Math.min(...vs), hi = Math.max(...vs);
  const sx = (x: number) => pad + ((x - x0) / Math.max(1, x1 - x0)) * (w - 2 * pad);
  const sy = (v: number) => h - pad - ((v - lo) / (hi - lo || 1)) * (h - 2 * pad);
  const d = pts.map((p, i) => `${i ? "L" : "M"}${sx(p[0]).toFixed(1)},${sy(p[1]).toFixed(1)}`).join("");
  const last = pts[pts.length - 1];
  return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" style="display:block;margin-top:4px" aria-hidden="true">` +
    `<path d="${d}" fill="none" stroke="${color}" stroke-width="1.5"/>` +
    `<circle cx="${sx(last[0]).toFixed(1)}" cy="${sy(last[1]).toFixed(1)}" r="2.5" fill="${color}"/></svg>` +
    `<span style="font-size:10px;opacity:.7">${x0}–${x1}</span>`;
}

// ---------------------------------------------------------------------------- Data status page
// Charts of the refresh log: one bar or point per refresh run, oldest first.
export type RunPoint = { label: string; when: string };
const GBYTES = 1024 ** 3;

function runAxis(runs: RunPoint[]): EChartsOption["xAxis"] {
  return {
    type: "category", data: runs.map((r) => r.label),
    axisLabel: { color: cssVar("--muted"), fontSize: 10, hideOverlap: true },
    axisLine: { lineStyle: { color: cssVar("--axis") } }, axisTick: { show: false },
  };
}

function runChrome(legend: boolean): EChartsOption {
  const base = chrome();
  return {
    ...base,
    grid: { left: 8, right: 16, top: legend ? 34 : 16, bottom: 8, containLabel: true },
    legend: legend ? { top: 0, left: 0, icon: "roundRect", itemWidth: 12, itemHeight: 8, textStyle: { color: cssVar("--ink-2") } } : undefined,
    tooltip: { ...(base.tooltip as object), trigger: "axis", confine: true },
  };
}

// Disk use by category after each run, stacked, with the 80% and 95% lines of the
// limit drawn when the total comes near enough for them to matter.
export function spaceOption(runs: RunPoint[], cats: { key: string; label: string }[], disk: Record<string, number>[], limit: number): EChartsOption {
  const totals = disk.map((d) => cats.reduce((t, c) => t + (d[c.key] ?? 0), 0));
  const showLimits = Math.max(0, ...totals) > limit * 0.5;
  const series: SeriesOption[] = cats.map((c, i) => ({
    type: "line", name: c.label, stack: "disk", areaStyle: { opacity: 0.85 }, symbol: "none", lineStyle: { width: 0 },
    color: seriesColor(i), data: disk.map((d) => +(((d[c.key] ?? 0) / GBYTES).toFixed(3))),
  }));
  if (showLimits) series.push({
    type: "line", name: "limit", data: [], silent: true, markLine: {
      symbol: "none", silent: true, label: { color: cssVar("--ink-2"), formatter: "{b}", position: "insideEndTop" },
      lineStyle: { color: cssVar("--ink-2"), type: "dashed", width: 1 },
      data: [{ yAxis: +((limit * 0.8) / GBYTES).toFixed(2), name: "80%" }, { yAxis: +((limit * 0.95) / GBYTES).toFixed(2), name: "95%" }],
    },
  });
  return {
    ...runChrome(true),
    legend: { ...(runChrome(true).legend as object), data: cats.map((c) => c.label) },
    xAxis: runAxis(runs),
    yAxis: { type: "value",
      axisLabel: { color: cssVar("--muted") }, splitLine: { lineStyle: { color: cssVar("--grid") } },
      max: showLimits ? Math.max(limit / GBYTES, ...totals.map((t) => t / GBYTES)) : undefined },
    tooltip: { ...(runChrome(true).tooltip as object), valueFormatter: (v: unknown) => `${(+(v as number)).toFixed(2)} GB` },
    series,
  };
}

// Rows added, changed and removed by each run, all sources together.
export function changesOption(runs: RunPoint[], added: number[], changed: number[], removed: number[]): EChartsOption {
  const bar = (name: string, data: number[], i: number): SeriesOption => ({
    type: "bar", name, stack: "rows", data, color: seriesColor(i), barMaxWidth: 18,
    itemStyle: { borderColor: cssVar("--surface"), borderWidth: 1 },
  });
  return {
    ...runChrome(true),
    xAxis: runAxis(runs),
    yAxis: { type: "value",
      axisLabel: { color: cssVar("--muted"), formatter: (v: number) => compact(v) }, splitLine: { lineStyle: { color: cssVar("--grid") } } },
    tooltip: { ...(runChrome(true).tooltip as object), valueFormatter: (v: unknown) => (+(v as number)).toLocaleString("en") },
    series: [bar("Added", added, 0), bar("Changed", changed, 1), bar("Removed", removed, 2)],
  };
}

// How long each run took; failed runs in red, named in the tooltip.
export function healthOption(runs: (RunPoint & { minutes: number | null; ok: boolean; note: string })[]): EChartsOption {
  return {
    ...runChrome(false),
    xAxis: runAxis(runs),
    yAxis: { type: "value",
      axisLabel: { color: cssVar("--muted") }, splitLine: { lineStyle: { color: cssVar("--grid") } } },
    tooltip: {
      ...(runChrome(false).tooltip as object), trigger: "item",
      formatter: (p: unknown) => {
        const r = runs[(p as { dataIndex: number }).dataIndex];
        return `<b>${r.when}</b><br/>${r.ok ? "Passed" : "<b>Failed</b>"}${r.minutes !== null ? `, ${r.minutes.toFixed(1)} min` : ""}<br/>${r.note}`;
      },
    },
    series: [{
      type: "bar", barMaxWidth: 18,
      data: runs.map((r) => ({ value: r.minutes ?? 0, itemStyle: { color: r.ok ? seriesColor(0) : cssVar("--div-neg-3"), borderRadius: [3, 3, 0, 0] } })),
    }],
  };
}

// ----------------------------------------------------------------------------- forecasts
// A band between two lines: an invisible lower line with the gap stacked on it.
function band(id: string, years: number[], lo: (number | null)[], hi: (number | null)[], color: string, opacity: number): SeriesOption[] {
  const ok = years.map((_, i) => lo[i] !== null && hi[i] !== null && lo[i] !== undefined && hi[i] !== undefined);
  if (!ok.some(Boolean)) return [];
  const base = { type: "line" as const, stack: id, showSymbol: false, silent: true, lineStyle: { width: 0 }, tooltip: { show: false } };
  return [
    { ...base, id: `${id}:lo`, name: id, data: years.map((y, i) => [y, ok[i] ? lo[i] : null]) },
    { ...base, id: `${id}:hi`, name: id, data: years.map((y, i) => [y, ok[i] ? (hi[i] as number) - (lo[i] as number) : null]),
      areaStyle: { color, opacity } },
  ];
}

// The what-if's total population: the UN projection with its 95% and 80% ranges
// (where loaded) and low/high variants, and the scenario on top.
export function whatifOption(years: number[], baseline: number[], scenario: number[], ranges: Record<string, (number | null)[]>,
  changed: boolean): EChartsOption {
  const base = chrome();
  const un = cssVar("--muted");
  const accent = seriesColor(0);
  const series: SeriesOption[] = [
    ...band("UN 95% range", years, ranges.lower95 ?? [], ranges.upper95 ?? [], un, 0.12),
    ...band("UN 80% range", years, ranges.lower80 ?? [], ranges.upper80 ?? [], un, 0.18),
  ];
  for (const [k, label] of [["low", "UN low variant"], ["high", "UN high variant"]] as const) {
    if (ranges[k]) series.push({ type: "line", id: k, name: label, showSymbol: false, color: un,
      lineStyle: { width: 1, type: "dotted" }, data: years.map((y, i) => [y, ranges[k][i]]) });
  }
  series.push({ type: "line", id: "un", name: "UN projection", showSymbol: false, color: un, lineStyle: { width: 2 },
    data: years.map((y, i) => [y, baseline[i]]) });
  if (changed) series.push({ type: "line", id: "scenario", name: "Your scenario", showSymbol: false, color: accent,
    lineStyle: { width: 2.5 }, data: years.map((y, i) => [y, scenario[i]]) });
  const labels = new Map<string, string>();
  const fmt = new Map<string, (v: number) => string>();
  for (const s of series) {
    if (s.name && !String(s.id).includes(":")) {
      labels.set(String(s.name), String(s.name));
      fmt.set(String(s.name), (v) => formatValue(v, "persons"));
    }
  }
  return {
    ...base,
    grid: { left: 8, right: 16, top: 40, bottom: 8, containLabel: true },
    legend: { top: 0, left: 0, icon: "roundRect", itemWidth: 12, itemHeight: 8, textStyle: { color: cssVar("--ink-2") },
      data: series.filter((s) => !String(s.id).endsWith(":lo")).map((s) => String(s.name)).filter((n, i, a) => a.indexOf(n) === i) },
    yAxis: { ...(yAxis("persons") as object), name: "", scale: true },
    series,
    tooltip: { ...(base.tooltip as object), formatter: tooltipFormatter(labels, fmt) },
  };
}

// v rounded down (or up) to two significant figures.
function niceFloor(v: number, up = false): number {
  if (v === 0) return 0;
  const mag = 10 ** (Math.floor(Math.log10(Math.abs(v))) - 1);
  return (up ? Math.ceil(v / mag) : Math.floor(v / mag)) * mag;
}

// A small chart of one what-if input: the UN path and the scenario's.
export function inputOption(years: number[], baseline: number[], scenario: number[], unit: string, decimals: number,
  heldFrom: number | null): EChartsOption {
  const base = chrome();
  const un = cssVar("--muted");
  const changed = scenario.some((v, i) => Math.abs(v - baseline[i]) > 1e-9);
  const series: SeriesOption[] = [
    { type: "line", id: "un", name: "UN", showSymbol: false, color: un, lineStyle: { width: 1.5 }, data: years.map((y, i) => [y, baseline[i]]),
      markArea: heldFrom ? { silent: true, itemStyle: { color: un, opacity: 0.08 }, data: [[{ xAxis: heldFrom }, { xAxis: years[years.length - 1] }]] } : undefined },
  ];
  if (changed) series.push({ type: "line", id: "you", name: "Yours", showSymbol: false, color: seriesColor(0), lineStyle: { width: 2 },
    data: years.map((y, i) => [y, scenario[i]]) });
  const fmt = new Map([["UN", (v: number) => formatValue(v, unit, decimals)], ["Yours", (v: number) => formatValue(v, unit, decimals)]]);
  return {
    ...base,
    animation: false,
    grid: { left: 2, right: 8, top: 8, bottom: 2, containLabel: true },
    xAxis: { ...(base.xAxis as object), axisLabel: { color: cssVar("--muted"), fontSize: 9, formatter: (v: number) => String(v) } },
    // A flat path would otherwise get a needlessly wide axis.
    yAxis: { ...(yAxis(unit) as object), name: "", scale: true,
      min: (v: { min: number; max: number }) => niceFloor(v.min - Math.max((v.max - v.min) * 0.1, Math.abs(v.min) * 0.05 || 1)),
      max: (v: { min: number; max: number }) => niceFloor(v.max + Math.max((v.max - v.min) * 0.1, Math.abs(v.max) * 0.05 || 1), true),
      axisLabel: { color: cssVar("--muted"), fontSize: 9, formatter: (v: number) => compact(v) } },
    series,
    tooltip: { ...(base.tooltip as object), confine: true, formatter: tooltipFormatter(new Map([["UN", "UN"], ["Yours", "Yours"]]), fmt) },
  };
}

// Past forecasts against what happened: each release's path as a thin line
// (newer releases darker), the outcome as a thick one.
export function trackOption(actual: [number, number][], paths: { release: string; points: [number, number][] }[],
  unit: string, decimals: number, from: number): EChartsOption {
  const base = chrome();
  const shown = paths.filter((p) => p.points.some(([y]) => y >= from));
  const n = shown.length;
  const series: SeriesOption[] = shown.map((p, i) => ({
    type: "line", id: `r${p.release}`, name: p.release, showSymbol: false,
    color: seriesColor(1), lineStyle: { width: 1, opacity: 0.25 + 0.6 * (n > 1 ? i / (n - 1) : 1) },
    data: p.points.filter(([y]) => y >= from - 1), z: 2,
  }));
  series.push({ type: "line", id: "actual", name: "What happened", showSymbol: false, color: cssVar("--ink"), lineStyle: { width: 2.5 },
    data: actual.filter(([y]) => y >= from), z: 5 });
  return {
    ...base,
    grid: { left: 8, right: 16, top: 16, bottom: 8, containLabel: true },
    yAxis: { ...(yAxis(unit) as object), scale: true },
    series,
    tooltip: {
      ...(base.tooltip as object), confine: true,
      // The outcome for the year, then what the last few releases had forecast for it.
      formatter: (params: unknown) => {
        const list = params as { seriesId: string; seriesName: string; value: [number, number] }[];
        if (!list.length) return "";
        const year = list[0].value[0];
        const happened = list.find((p) => p.seriesId === "actual");
        const made = list.filter((p) => p.seriesId !== "actual").slice(-8).reverse();
        return [`<b>${xLabel(year)}</b>`,
          happened ? `What happened: <b>${formatValue(happened.value[1], unit, decimals)}</b>` : "Not known yet",
          ...(made.length ? ["Forecast in:", ...made.map((p) => `&nbsp;&nbsp;${p.seriesName}: ${formatValue(p.value[1], unit, decimals)}`)] : []),
        ].join("<br/>");
      },
    },
  };
}

// Source comparison: one line per source for one country, the default source first and
// heaviest; years where the sources differ are shaded.
export function sourcesOption(sources: { source_id: string; name: string; points: [number, number, string][] }[],
  differing: number[], unit: string, decimals: number): EChartsOption {
  const base = chrome();
  const series: SeriesOption[] = sources.map((s, i) => ({
    type: "line", id: s.source_id, name: s.name, showSymbol: false, color: seriesColor(i),
    lineStyle: { width: i === 0 ? 2.5 : 1.8, type: i === 0 ? "solid" : "dashed" },
    data: s.points.map(([y, v]) => [y, v]), z: 5 - i,
  }));
  if (series.length && differing.length) {
    (series[0] as { markArea?: unknown }).markArea = {
      silent: true, itemStyle: { color: cssVar("--warn-bg"), opacity: 0.8 },
      data: differing.map((y) => [{ xAxis: y - 0.5 }, { xAxis: y + 0.5 }]),
    };
  }
  return {
    ...base,
    grid: { left: 8, right: 16, top: 36, bottom: 8, containLabel: true },
    legend: { top: 0, textStyle: { color: cssVar("--ink-2") } },
    yAxis: { ...(yAxis(unit) as object), scale: true },
    series,
    tooltip: {
      ...(base.tooltip as object), confine: true,
      formatter: (params: unknown) => {
        const list = params as { seriesName: string; value: [number, number]; color: string }[];
        if (!list.length) return "";
        return [`<b>${list[0].value[0]}</b>`, ...list.map((p) =>
          `<span style="color:${p.color}">●</span> ${p.seriesName}: <b>${formatValue(p.value[1], unit, decimals)}</b>`)].join("<br/>");
      },
    },
  };
}

// Around events: one thin line per event (years from the event on the x axis), the
// average in bold and, if asked, the comparison's average dashed.
export function aroundOption(offsets: number[], events: { label: string; values: (number | null)[] }[],
  mean: (number | null)[], compare: (number | null)[] | null, compareName: string, unit: string): EChartsOption {
  const base = chrome();
  const faint = cssVar("--muted");
  const series: SeriesOption[] = events.map((e, i) => ({
    type: "line", id: `ev${i}`, name: e.label, showSymbol: false, data: offsets.map((o, k) => [o, e.values[k]]),
    lineStyle: { width: 1, color: faint, opacity: 0.45 }, itemStyle: { color: faint }, emphasis: { focus: "series" }, z: 1,
  }));
  series.push({ type: "line", id: "mean", name: "Average", data: offsets.map((o, k) => [o, mean[k]]), symbolSize: 6,
    lineStyle: { width: 3, color: seriesColor(0) }, itemStyle: { color: seriesColor(0) }, z: 3,
    markLine: { symbol: "none", silent: true, label: { show: true, formatter: "event", color: faint },
      lineStyle: { color: faint, type: "dashed" }, data: [{ xAxis: 0 }] } });
  if (compare) series.push({ type: "line", id: "compare", name: `${compareName}, same years`, data: offsets.map((o, k) => [o, compare[k]]),
    symbolSize: 5, lineStyle: { width: 2, type: "dashed", color: seriesColor(1) }, itemStyle: { color: seriesColor(1) }, z: 2 });
  return {
    ...base,
    xAxis: { ...(base.xAxis as object), min: offsets[0], max: offsets[offsets.length - 1], interval: 1,
      axisLabel: { color: faint, formatter: (v: number) => (v === 0 ? "year 0" : v > 0 ? `+${v}` : String(v)) } },
    yAxis: { ...(yAxis(unit) as object), axisLine: { onZero: false } } as EChartsOption["yAxis"],
    legend: { top: 0, left: 0, data: ["Average", ...(compare ? [`${compareName}, same years`] : [])], textStyle: { color: cssVar("--ink-2") } },
    grid: { ...(base.grid as object), top: 40 },
    tooltip: { trigger: "item", backgroundColor: cssVar("--surface"), borderColor: cssVar("--border"), textStyle: { color: cssVar("--ink") },
      formatter: (p: unknown) => {
        const x = p as { seriesName: string; value: [number, number] };
        return `${x.seriesName}<br/>year ${x.value[0] > 0 ? "+" : ""}${x.value[0]}: <b>${x.value[1] === null ? "–" : compact(x.value[1])}</b>`;
      } },
    series,
  };
}

// An energy mix: each fuel stacked as an area, year by year, in TWh or as a share
// of the total. Fuels keep their colour whatever is missing; a thin surface-coloured
// edge separates the bands.
export type MixPart = { key: string; label: string; color: string; values: Map<number, number> };

// Only years where most fuels have a figure: early years often have just one or two
// (hydro alone, say), which would draw as a sudden jump rather than a change in the mix.
export function mixYears(parts: MixPart[]): number[] {
  return [...new Set(parts.flatMap((p) => [...p.values.keys()]))].sort((a, b) => a - b)
    .filter((y) => parts.filter((p) => p.values.has(y)).length >= Math.ceil(parts.length * 0.75));
}

export function energyMixOption(parts: MixPart[], share: boolean): EChartsOption {
  const years = mixYears(parts);
  const total = new Map(years.map((y) => [y, parts.reduce((t, p) => t + (p.values.get(y) ?? 0), 0)]));
  const value = (p: MixPart, y: number) => {
    const v = p.values.get(y);
    if (v === undefined) return null;
    return share ? (total.get(y) ? (v / total.get(y)!) * 100 : null) : v;
  };
  const base = chrome();
  const surface = cssVar("--surface");
  const fmt = (v: number) => (share ? `${v.toFixed(1)}%` : `${formatValue(v, "TWh", v < 10 ? 1 : 0)}`);
  return {
    ...base,
    grid: { ...(base.grid as object), top: 44 },
    legend: { top: 0, left: 0, icon: "roundRect", itemWidth: 12, itemHeight: 8, type: "scroll",
      data: parts.map((p) => p.label), textStyle: { color: cssVar("--ink-2") } },
    yAxis: { type: "value", max: share ? 100 : undefined, name: share ? "%" : "TWh",
      axisLabel: { color: cssVar("--muted"), formatter: (v: number) => compact(v) },
      splitLine: { lineStyle: { color: cssVar("--grid") } }, nameTextStyle: { color: cssVar("--muted"), align: "left" } },
    series: parts.map((p) => ({
      type: "line" as const, name: p.label, stack: "mix", color: p.color, symbol: "none", connectNulls: false,
      areaStyle: { opacity: 0.9 }, lineStyle: { width: 1, color: surface }, emphasis: { focus: "series" as const },
      data: years.map((y) => [y, value(p, y)]),
    })),
    tooltip: { ...(base.tooltip as object), confine: true, formatter: (params: unknown) => {
      const list = (Array.isArray(params) ? params : [params]) as { seriesName: string; value: [number, number | null]; color: string }[];
      if (!list.length) return "";
      const y = list[0].value[0];
      const rows = [...list].reverse().filter((p) => p.value[1] !== null && p.value[1] !== undefined).map((p) =>
        `<span style="display:inline-block;width:8px;height:8px;border-radius:2px;background:${p.color};margin-right:6px"></span>${p.seriesName}: <b>${fmt(p.value[1]!)}</b>`);
      return [`<b>${y}</b>${share ? "" : ` · total ${fmt(total.get(y) ?? 0)}`}`, ...rows].join("<br/>");
    } },
  };
}

// Plain lines on one axis for the country page cards (house prices against income,
// migrants in and out, years of schooling). Each line's projections (status P) are
// dashed; `stack` turns them into stacked areas (shares that add up to 100).
export type CardLine = { key: string; label: string; color: string; points: [number, number, string][] };
export type CardOptions = {
  unit: string; decimals: number; stack?: boolean; max?: number;
  refY?: { value: number; label: string }; refX?: { value: number; label: string };
};

export function cardLinesOption(lines: CardLine[], o: CardOptions): EChartsOption {
  const base = chrome();
  const surface = cssVar("--surface");
  const fmt = (v: number) => formatValue(v, o.unit, o.decimals);
  const series: SeriesOption[] = [];
  // Stacked lines are added up point by point in order, so every line needs the same x values:
  // a year one line lacks (a group a source left out that edition) counts as 0, or the bands
  // would slide against each other and spill past 100%.
  if (o.stack && lines.length > 1) {
    const xs = [...new Set(lines.flatMap((l) => l.points.map((p) => p[0])))].sort((a, b) => a - b);
    const projFrom = Math.min(...lines.flatMap((l) => l.points.filter((p) => p[2] === "P").map((p) => p[0])), Infinity);
    lines = lines.map((l) => {
      const by = new Map(l.points.map((p) => [p[0], p]));
      return { ...l, points: xs.map((x) => by.get(x) ?? ([x, 0, x >= projFrom ? "P" : "E"] as typeof l.points[number])) };
    });
  }
  for (const l of lines) {
    const est = l.points.filter((p) => p[2] !== "P");
    const proj = l.points.filter((p) => p[2] === "P");
    // The projection starts from the last estimate, so the line has no gap.
    const joined = est.length && proj.length ? [est[est.length - 1], ...proj] : proj;
    for (const [part, pts] of [["E", est], ["P", joined]] as const) {
      if (!pts.length) continue;
      series.push({
        type: "line", id: `${l.key}:${part}`, name: l.label, color: l.color, symbol: "none", connectNulls: true,
        stack: o.stack ? `mix:${part}` : undefined,
        lineStyle: o.stack ? { width: 1, color: surface } : { width: 2, type: part === "P" ? "dashed" : "solid" },
        areaStyle: o.stack ? { opacity: part === "P" ? 0.7 : 0.9 } : undefined,
        emphasis: { focus: "series" },
        data: pts.map((p) => [p[0], p[1]]),
      });
    }
  }
  if (o.refY || o.refX) {
    series.push({
      type: "line", id: "ref", data: [], silent: true, tooltip: { show: false },
      markLine: { symbol: "none", silent: true, animation: false,
        label: { color: cssVar("--ink-2"), fontSize: 10, formatter: (p: { name: string }) => p.name },
        data: [
          ...(o.refY ? [{ yAxis: o.refY.value, name: o.refY.label, label: { position: "insideEndTop" as const },
            lineStyle: { color: cssVar("--muted"), type: "dashed" as const, width: 1 } }] : []),
          ...(o.refX ? [{ xAxis: o.refX.value, name: o.refX.label, label: { position: "insideEndTop" as const },
            lineStyle: { color: cssVar("--axis"), type: "solid" as const, width: 1 } }] : []),
        ] },
    });
  }
  return {
    ...base,
    grid: { ...(base.grid as object), top: lines.length > 1 ? 52 : 28 },
    legend: lines.length > 1 ? { top: 0, left: 0, icon: "roundRect", itemWidth: 12, itemHeight: 8, type: "scroll",
      data: lines.map((l) => l.label), textStyle: { color: cssVar("--ink-2") } } : undefined,
    yAxis: { ...(yAxis(o.unit) as object), max: o.max, scale: !o.stack && o.unit !== "persons" },
    series,
    tooltip: { ...(base.tooltip as object), confine: true, formatter: (params: unknown) => {
      const list = (Array.isArray(params) ? params : [params]) as { seriesId: string; seriesName: string; value: [number, number]; color: string }[];
      if (!list.length) return "";
      const seen = new Set<string>();
      const rows = list.filter((p) => p.seriesId !== "ref" && !seen.has(p.seriesName) && seen.add(p.seriesName))
        .map((p) => `<span style="display:inline-block;width:8px;height:8px;border-radius:2px;background:${p.color};margin-right:6px"></span>`
          + `${p.seriesName}: <b>${fmt(p.value[1])}</b>${p.seriesId.endsWith(":P") ? " <span style='opacity:.7'>(projection)</span>" : ""}`);
      return [`<b>${Math.round(list[0].value[0])}</b>`, ...(o.stack ? [...rows].reverse() : rows)].join("<br/>");
    } },
  };
}

// ----------------------------------------------------------------------------- relationships
const num = (v: number, d = 1) => (Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(d));

// Every country-year's change of X (across) against Y (up), faint; one chosen country on top.
export function relationScatterOption(points: [string, number, number, number][], names: Record<string, string>,
  o: { xName: string; yName: string; xUnit: string; yUnit: string; highlight?: string }): EChartsOption {
  const base = chrome();
  const all = points.filter((p) => p[0] !== o.highlight);
  const mine = points.filter((p) => p[0] === o.highlight);
  // trim the far tails so a few extreme years do not squash the cloud
  const q = (vals: number[], f: number) => { const s = [...vals].sort((a, b) => a - b); return s[Math.floor(f * (s.length - 1))] ?? 0; };
  const xs = points.map((p) => p[2]), ys = points.map((p) => p[3]);
  const nice = (v: number, up: boolean) => { const m = Math.abs(v) >= 5 ? 1 : 0.1; return (up ? Math.ceil(v / m) : Math.floor(v / m)) * m; };
  const [x0, x1, y0, y1] = [nice(q(xs, 0.005), false), nice(q(xs, 0.995), true), nice(q(ys, 0.005), false), nice(q(ys, 0.995), true)];
  return {
    ...base,
    grid: { left: 8, right: 24, top: 28, bottom: 28, containLabel: true },
    xAxis: { ...(base.xAxis as object), min: x0, max: x1, name: o.xUnit, nameLocation: "middle", nameGap: 26,
      nameTextStyle: { color: cssVar("--muted") }, axisLabel: { color: cssVar("--muted"), formatter: (v: number) => compact(v) } },
    yAxis: { type: "value", min: y0, max: y1, name: o.yUnit, nameTextStyle: { color: cssVar("--muted"), align: "left" },
      axisLabel: { color: cssVar("--muted"), formatter: (v: number) => compact(v) }, splitLine: { lineStyle: { color: cssVar("--grid") } } },
    tooltip: { ...(base.tooltip as object), trigger: "item", confine: true,
      formatter: (p: unknown) => {
        const v = (p as { value: [number, number, string, number] }).value;
        return `<b>${names[v[2]] ?? v[2]} ${v[3]}</b><br/>${o.xName}: ${num(v[0])} (${o.xUnit})<br/>${o.yName}: ${num(v[1])} (${o.yUnit})`;
      } },
    series: [
      { type: "scatter", name: "All countries", symbolSize: 4, itemStyle: { color: seriesColor(0), opacity: 0.25 },
        data: all.map((p) => [p[2], p[3], p[0], p[1]]), large: all.length > 4000 },
      ...(mine.length ? [{ type: "scatter" as const, name: names[o.highlight!] ?? o.highlight, symbolSize: 7,
        itemStyle: { color: seriesColor(1), opacity: 1 }, data: mine.map((p) => [p[2], p[3], p[0], p[1]]) }] : []),
    ],
  };
}

// The correlation of X's change k years earlier with Y's change, k from -5 to 5.
export function lagOption(lags: (number | null)[], xName: string, yName: string): EChartsOption {
  const base = chrome();
  const half = (lags.length - 1) / 2;
  const labels = lags.map((_, i) => i - half);
  return {
    ...base,
    grid: { left: 8, right: 16, top: 24, bottom: 30, containLabel: true },
    xAxis: { type: "category", data: labels.map(String), name: "years", nameLocation: "middle", nameGap: 24,
      nameTextStyle: { color: cssVar("--muted") }, axisLabel: { color: cssVar("--muted"),
        formatter: (v: string) => (v === "0" ? "same year" : +v > 0 ? `+${v}` : v) },
      axisLine: { lineStyle: { color: cssVar("--axis") } } },
    yAxis: { type: "value", min: -1, max: 1, axisLabel: { color: cssVar("--muted") }, splitLine: { lineStyle: { color: cssVar("--grid") } } },
    tooltip: { ...(base.tooltip as object), trigger: "axis", axisPointer: { type: "shadow" }, formatter: (p: unknown) => {
      const it = (p as { dataIndex: number; value: number | null }[])[0];
      const k = labels[it.dataIndex];
      const when = k === 0 ? "in the same year" : k > 0 ? `${k} year${k > 1 ? "s" : ""} after ${xName}` : `${-k} year${k < -1 ? "s" : ""} before ${xName}`;
      return `Change in ${yName} ${when}<br/>correlation <b>${it.value === null ? "–" : it.value.toFixed(2)}</b>`;
    } },
    series: [{ type: "bar", data: lags.map((v) => ({ value: v, itemStyle: { color: (v ?? 0) >= 0 ? cssVar("--div-pos-2") : cssVar("--div-neg-2") } })) }],
  };
}

// Before and after an event: the gap to comparable countries, year by year, with a ±2 standard error band.
export function eventPathOption(h: number[], effect: (number | null)[], se: (number | null)[], unit: string, label: string): EChartsOption {
  const base = chrome();
  const lo = effect.map((v, i) => (v === null || se[i] === null ? null : v - 2 * se[i]!));
  const band = effect.map((v, i) => (v === null || se[i] === null ? null : 4 * se[i]!));
  return {
    ...base,
    grid: { left: 8, right: 16, top: 28, bottom: 28, containLabel: true },
    xAxis: { type: "category", data: h.map((v) => (v === 0 ? "event" : v > 0 ? `+${v}` : String(v))), boundaryGap: false,
      axisLabel: { color: cssVar("--muted") }, axisLine: { lineStyle: { color: cssVar("--axis") } } },
    yAxis: { type: "value", name: unit, nameTextStyle: { color: cssVar("--muted"), align: "left" },
      axisLabel: { color: cssVar("--muted"), formatter: (v: number) => compact(v) }, splitLine: { lineStyle: { color: cssVar("--grid") } } },
    tooltip: { ...(base.tooltip as object), trigger: "axis", formatter: (p: unknown) => {
      const it = (p as { dataIndex: number }[])[0];
      const v = effect[it.dataIndex], s = se[it.dataIndex];
      return `${h[it.dataIndex] === 0 ? "Event year" : `${h[it.dataIndex]} years`}<br/>${label}: <b>${v === null ? "–" : num(v, 2)}</b>${s ? ` ± ${num(2 * s, 2)}` : ""} (${unit})`;
    } },
    series: [
      { type: "line", stack: "band", stackStrategy: "all", data: lo, symbol: "none", lineStyle: { opacity: 0 }, silent: true },
      { type: "line", stack: "band", stackStrategy: "all", data: band, symbol: "none", lineStyle: { opacity: 0 }, silent: true,
        areaStyle: { color: seriesColor(0), opacity: 0.15 } },
      { type: "line", name: label, data: effect, symbol: "circle", symbolSize: 5, color: seriesColor(0), lineStyle: { width: 2 },
        markLine: { symbol: "none", silent: true, data: [{ yAxis: 0 }, { xAxis: "event" }], lineStyle: { color: cssVar("--axis"), type: "dashed" }, label: { show: false } } },
    ],
  };
}
