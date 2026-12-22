// Big shocks on timelines: types and calls, the sums that line shocks up at their start
// ("Compare the shocks"), the big moves the app finds itself, and the two chart options:
// the long timeline with a band per shock (the band is exactly the stretch compared) and the
// shocks side by side, each starting at 100 (or at 0 for rates, as a change in points).

import type { EChartsOption, SeriesOption } from "echarts";
import { get } from "@/lib/api";
import { chrome } from "@/lib/charts";
import { cssVar } from "@/lib/colors";
import { compact } from "@/lib/format";

// ------------------------------------------------------------------ types and calls
export type ShockMeasure = "index" | "points";
export type Shock = { id: string; start: string; title: string; note: string; url?: string | null; episode?: string | null;
  found?: boolean };
export type ShockAreaCard = { id: string; name: string; group: string; title: string; measure: ShockMeasure; money: "usd" | "own" | "none";
  window: [number, number]; choices: { label: string; indicator: string; unit: string }[]; entities: { id: string; name: string }[]; shocks: number };
export type ShockListing = { groups: Record<string, string>; areas: ShockAreaCard[] };
export type ShockView = { id: string; name: string; title: string; group: string; measure: ShockMeasure; money: "usd" | "own" | "none";
  money_shown: "real" | "nominal" | "none"; money_note: string | null; window: [number, number]; choice: number; choice_label: string;
  indicator: string; unit: string; chained: boolean; inverted: boolean; entity: string; entity_name: string;
  points: [string, number][]; shocks: Shock[]; today: string };

export const shocksApi = {
  list: () => get<ShockListing>("/shocks"),
  area: (id: string, q: { choice?: number; entity?: string; money?: "real" | "nominal" } = {}) =>
    get<ShockView>(`/shocks/${encodeURIComponent(id)}`, q),
};

// ------------------------------------------------------------------ months
// A month as a whole number (2008-07 -> 2008 * 12 + 6), so "months after" is a subtraction.
export const monthNo = (ym: string) => +ym.slice(0, 4) * 12 + (+ym.slice(5, 7) || 1) - 1;
export const monthText = (n: number) => `${Math.floor(n / 12)}-${String((n % 12) + 1).padStart(2, "0")}`;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export const monthName = (ym: string) => `${MONTHS[(+ym.slice(5, 7) || 1) - 1]} ${ym.slice(0, 4)}`;
export const monthX = (n: number) => Math.floor(n / 12) + (n % 12) / 12;

// The windows offered: months before and after the start.
export const WINDOWS: { w: [number, number]; label: string }[] = [
  { w: [6, 18], label: "−6 to +18 months" }, { w: [12, 36], label: "−1 to +3 years" }, { w: [24, 60], label: "−2 to +5 years" }];
// Yearly figures (a chart of years) are compared over years, not months.
export const YEAR_WINDOWS: { w: [number, number]; label: string }[] = [
  { w: [24, 60], label: "−2 to +5 years" }, { w: [36, 120], label: "−3 to +10 years" }];

// ------------------------------------------------------------------ lining up
export type Path = { shock: Shock; base: number; baseMonth: number; points: [number, number][]; latest: boolean };

// Each shock's path, from `before` months ahead of its start to `after` months on: the value at the
// start = 100 (index) or 0 (points). The start value is the last figure at or before the start month,
// so quarterly and yearly series line up too. Shocks with no figure at the start are left out.
export function align(points: [string, number][], shocks: Shock[], before: number, after: number, measure: ShockMeasure): Path[] {
  const pts = points.map(([d, v]) => [monthNo(d), v] as [number, number]);
  const lastShock = shocks.filter((s) => !s.found).map((s) => s.start).sort().at(-1);
  const out: Path[] = [];
  for (const s of shocks) {
    const m0 = monthNo(s.start);
    let k = -1;
    for (let i = 0; i < pts.length && pts[i][0] <= m0; i++) k = i;
    if (k < 0 || m0 - pts[k][0] > 12) continue;
    const base = pts[k][1];
    if (measure === "index" && !(base > 0)) continue;
    const rel = (v: number) => (measure === "index" ? (100 * v) / base : v - base);
    const path = pts.filter(([m]) => m >= m0 - before && m <= m0 + after).map(([m, v]) => [m - m0, rel(v)] as [number, number]);
    if (path.length < 2) continue;
    out.push({ shock: s, base, baseMonth: pts[k][0], points: path, latest: !s.found && s.start === lastShock });
  }
  return out;
}

// The biggest move in the months after the start: "+85% in 16 months" or "+2.1 points in 9 months".
export function bigMove(p: Path, measure: ShockMeasure, yearly = false): { change: number; months: number; text: string } | null {
  let best = 0, at = 0;
  for (const [k, v] of p.points) {
    if (k < 0) continue;
    const d = measure === "index" ? v - 100 : v;
    if (Math.abs(d) > Math.abs(best)) { best = d; at = k; }
  }
  if (!at && !best) return null;
  const sign = best >= 0 ? "+" : "−";
  const size = measure === "index" ? `${sign}${Math.abs(Math.round(best))}%` : `${sign}${Math.abs(best).toFixed(1)} points`;
  const span = yearly ? `${Math.round(at / 12)} year${Math.round(at / 12) === 1 ? "" : "s"}` : `${at} month${at === 1 ? "" : "s"}`;
  return { change: best, months: at, text: at ? `${size} in ${span}` : "no move yet" };
}

// Big moves the app finds itself (Settings: Found shocks): a rise or fall of at least `pct`% (index)
// or `pts` points within six months, more than a window away from any typed-in shock and from each other.
export function foundShocks(points: [string, number][], typed: Shock[], measure: ShockMeasure, window: [number, number],
  { pct = 30, pts = 2 } = {}): Shock[] {
  const ser = points.map(([d, v]) => [monthNo(d), v] as [number, number]);
  const taken = typed.map((s) => monthNo(s.start));
  const out: Shock[] = [];
  for (let i = 0; i < ser.length; i++) {
    const [m0, v0] = ser[i];
    if (taken.some((t) => Math.abs(t - m0) < window[1])) continue;
    let hit: number | null = null;
    for (let j = i + 1; j < ser.length && ser[j][0] - m0 <= 6; j++) {
      const v = ser[j][1];
      const big = measure === "index" ? v0 > 0 && Math.abs(v / v0 - 1) * 100 >= pct : Math.abs(v - v0) >= pts;
      if (big) { hit = v - v0; break; }
    }
    if (hit === null) continue;
    const ym = monthText(m0);
    out.push({ id: `found-${ym}`, start: ym, found: true, title: `Big ${hit > 0 ? "rise" : "fall"} from ${monthName(ym)}`,
      note: "Found in the figures: no note typed in for this one." });
    taken.push(m0);
  }
  return out;
}

// ------------------------------------------------------------------ charts
const fmt = (v: number) => (Math.abs(v) >= 1000 ? compact(v) : Math.abs(v) >= 10 ? v.toFixed(0) : v.toFixed(Math.abs(v) >= 1 ? 1 : 2));
const kLabel = (k: number, yearly: boolean) => (k === 0 ? "start" : yearly ? `${k > 0 ? "+" : "−"}${Math.abs(k / 12)} yr`
  : `${k > 0 ? "+" : "−"}${Math.abs(k)} mo`);

// The long timeline: the series, one band per shock (`before` months ahead of its start to `after`
// months on: the stretch "Compare the shocks" draws), its year above the band's highest point, and
// a line at the start of the shock hovered.
export function timelineOption(points: [string, number][], shocks: Shock[], window: [number, number], unit: string,
  hot: string | null, yearly = false): EChartsOption {
  const base = chrome();
  const ink = cssVar("--ink"), accent = cssVar("--div-neg-2") || "#d0472b", muted = cssVar("--muted");
  const ser = points.map(([d, v]) => [monthX(monthNo(d)), v] as [number, number]);
  const lastX = ser.at(-1)?.[0] ?? 0, firstX = ser[0]?.[0] ?? 0;
  const inView = shocks.filter((s) => { const x = monthX(monthNo(s.start)); return x >= firstX - 1 && x <= lastX + 0.1; });
  const areas = inView.map((s) => {
    const m0 = monthNo(s.start);
    const on = s.id === hot;
    return [{ xAxis: monthX(m0 - window[0]), name: s.title, shockId: s.id,
      itemStyle: { color: s.found ? muted : on ? accent : muted, opacity: on ? 0.28 : s.found ? 0.08 : 0.16 } },
      { xAxis: Math.min(monthX(m0 + window[1]), lastX) }];
  });
  // each shock's year above the highest point in its band
  const labels = inView.filter((s) => !s.found).map((s) => {
    const m0 = monthNo(s.start);
    const x0 = monthX(m0), x1 = monthX(m0 + window[1]);
    const inside = ser.filter(([x]) => x >= x0 && x <= x1);
    const top = inside.length ? Math.max(...inside.map(([, v]) => v)) : ser.find(([x]) => x >= x0)?.[1];
    return { value: [x0, top ?? 0], shockId: s.id, label: { formatter: s.start.slice(0, 4), color: s.id === hot ? accent : ink,
      fontWeight: s.id === hot ? 700 : 500 } };
  });
  const series: SeriesOption[] = [
    { type: "line", id: "series", name: "value", data: ser, showSymbol: false, lineStyle: { color: ink, width: 1.4 }, itemStyle: { color: ink },
      markArea: { silent: false, label: { show: false }, data: areas as never },
      markLine: hot ? { symbol: "none", silent: true, animation: false, label: { show: false }, lineStyle: { color: accent, type: "solid", width: 1.2 },
        data: inView.filter((s) => s.id === hot).map((s) => ({ xAxis: monthX(monthNo(s.start)) })) } : undefined } as SeriesOption,
    { type: "scatter", id: "labels", data: labels as never, symbolSize: 1, itemStyle: { color: "transparent" }, silent: false,
      label: { show: true, position: "top", distance: 6, fontSize: 12 }, labelLayout: { hideOverlap: true }, tooltip: { show: false } } as SeriesOption,
  ];
  return {
    ...base,
    animation: false,
    grid: { left: 8, right: 18, top: 24, bottom: 46, containLabel: true },
    xAxis: { ...(base.xAxis as object), axisLabel: { color: muted, formatter: (v: number) => String(Math.floor(v)), hideOverlap: true } },
    yAxis: { type: "value", scale: true, name: unit, nameTextStyle: { color: muted, align: "left" },
      axisLabel: { color: muted, formatter: (v: number) => fmt(v) }, splitLine: { lineStyle: { color: cssVar("--grid"), type: "dashed" } } },
    tooltip: { ...(base.tooltip as object), formatter: (params: unknown) => {
      const p = (Array.isArray(params) ? params : [params]).find((x) => (x as { seriesId?: string }).seriesId === "series") as { value: [number, number] } | undefined;
      if (!p) return "";
      const x = p.value[0], y = Math.floor(x + 1e-6), m = Math.round((x - y) * 12);
      return `${yearly ? y : `${MONTHS[m] ?? ""} ${y}`}: <b>${fmt(p.value[1])}</b> ${unit}`;
    } },
    dataZoom: [{ type: "slider", height: 16, bottom: 6, filterMode: "none" }, { type: "inside", filterMode: "none" }],
    series,
  };
}

// The shocks side by side: one line per shock from its start, the newest typed-in one bold, the one
// hovered in the accent colour, names at the line ends.
export function compareOption(paths: Path[], measure: ShockMeasure, window: [number, number], hot: string | null,
  yearly = false, narrow = false): EChartsOption {
  const base = chrome();
  const ink = cssVar("--ink"), accent = cssVar("--div-neg-2") || "#d0472b", muted = cssVar("--muted"), line = cssVar("--ink-2");
  const zero = measure === "index" ? 100 : 0;
  const series: SeriesOption[] = paths.map((p) => {
    const on = p.shock.id === hot;
    const color = on ? accent : p.latest ? ink : p.shock.found ? muted : line;
    return {
      type: "line", id: p.shock.id, name: p.shock.title, data: p.points, showSymbol: false, smooth: false, z: on ? 10 : p.latest ? 5 : 2,
      lineStyle: { color, width: on ? 3 : p.latest ? 2.6 : 1.1, opacity: hot && !on ? 0.55 : 1, type: p.shock.found ? "dashed" : "solid" },
      itemStyle: { color }, emphasis: { focus: "none", lineStyle: { width: 3 } },
      endLabel: { show: true, color: on ? accent : p.latest ? ink : line, fontWeight: on || p.latest ? 700 : 400, fontSize: 12,
        formatter: () => (narrow ? p.shock.start.slice(0, 4) : `${p.shock.start.slice(0, 4)} ${p.shock.title}`) },
      labelLayout: { moveOverlap: "shiftY" },
    } as SeriesOption;
  });
  series.push({ type: "line", id: "base", data: [], silent: true,
    markLine: { symbol: "none", silent: true, animation: false, label: { show: false },
      data: [{ yAxis: zero, lineStyle: { color: muted, type: "solid", width: 1 } }, { xAxis: 0, lineStyle: { color: muted, type: "dotted", width: 1 } }] } } as SeriesOption);
  const step = yearly ? 12 : window[1] > 24 ? 12 : 6;
  return {
    ...base,
    animation: false,
    grid: { left: 8, right: narrow ? 54 : 230, top: 24, bottom: 28, containLabel: true },
    xAxis: { type: "value", min: -window[0], max: window[1], interval: step,
      axisLabel: { color: muted, formatter: (k: number) => kLabel(k, yearly) }, axisLine: { lineStyle: { color: cssVar("--axis") } }, splitLine: { show: false } },
    yAxis: { type: "value", scale: true, name: measure === "index" ? "start = 100" : "change in points",
      nameTextStyle: { color: muted, align: "left" }, axisLabel: { color: muted, formatter: (v: number) => (measure === "index" ? v.toFixed(0) : `${v > 0 ? "+" : ""}${fmt(v)}`) },
      splitLine: { lineStyle: { color: cssVar("--grid"), type: "dashed" } } },
    tooltip: { show: true, trigger: "item", backgroundColor: cssVar("--surface"), borderColor: cssVar("--border"), textStyle: { color: ink },
      formatter: (p: unknown) => {
        const q = p as { seriesName?: string; value?: [number, number] };
        if (!q.value) return "";
        const v = q.value[1];
        return `${q.seriesName}<br/>${kLabel(q.value[0], yearly)}: <b>${measure === "index" ? `${v.toFixed(0)} (${v >= 100 ? "+" : "−"}${Math.abs(v - 100).toFixed(0)}%)` : `${v > 0 ? "+" : ""}${v.toFixed(2)} points`}</b>`;
      } },
    series,
  };
}

// ------------------------------------------------------------------ any chart's events
// A chart's own figures and event bands as shocks ("Compare these" in a chart's ⋯ menu): one
// country's figures by month (daily ones averaged), its events as shocks, compared as an index,
// or as a change in points when the unit is a percentage.
export function fromChart(rows: { entity_id: string; period: string; value: number | null; status: string }[], entity: string,
  events: { event_id: string; entity_id: string; kind: string; title: string; start_date: string; url: string | null; detail?: string | null }[],
  unit: string, kindLabel: (k: string) => string): { points: [string, number][]; shocks: Shock[]; yearly: boolean; measure: ShockMeasure } {
  const by = new Map<string, number[]>();
  let yearly = true;
  for (const r of rows) {
    if (r.entity_id !== entity || r.value === null || r.status === "P") continue;
    const p = String(r.period);
    let ym: string;
    if (/^\d{4}$/.test(p)) ym = `${p}-01`;
    else {
      yearly = false;
      const q = /^(\d{4})-Q([1-4])$/.exec(p);
      ym = q ? `${q[1]}-${String(3 * +q[2] - 2).padStart(2, "0")}` : p.slice(0, 7);
    }
    by.set(ym, [...(by.get(ym) ?? []), r.value]);
  }
  const points = [...by.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([d, vs]) => [d, vs.reduce((a, b) => a + b, 0) / vs.length] as [string, number]);
  const seen = new Set<string>();
  const shocks: Shock[] = [];
  for (const e of [...events].sort((a, b) => a.start_date.localeCompare(b.start_date))) {
    if (e.entity_id !== entity && e.entity_id !== "world") continue;
    const start = e.start_date.slice(0, 7);
    if (seen.has(`${start}|${e.title}`)) continue;
    seen.add(`${start}|${e.title}`);
    const episode = e.url?.startsWith("/episodes/") ? e.url.slice("/episodes/".length) : null;
    shocks.push({ id: `ev-${e.event_id}`, start, title: e.title, note: `${kindLabel(e.kind)}${e.detail ? `: ${e.detail}` : ""}`.slice(0, 240),
      url: e.url && e.url.startsWith("http") ? e.url : null, episode });
  }
  const measure: ShockMeasure = /%|percent|per ?cent/i.test(unit) && !/index/i.test(unit) ? "points" : "index";
  return { points, shocks, yearly, measure };
}
