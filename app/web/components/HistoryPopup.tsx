"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { EChartsOption, SeriesOption } from "echarts";
import AskButton from "@/components/AskButton";
import EChart from "@/components/EChart";
import { api, send, type ForecastPoint, type Indicator, type SeriesRow } from "@/lib/api";
import { useChartEvents } from "@/lib/events";
import { chrome } from "@/lib/charts";
import { cssVar } from "@/lib/colors";
import { compact, formatValue } from "@/lib/format";
import { entityColors, FIXED_ENTITY } from "@/lib/look";
import { periodWords, px, xLabel } from "@/lib/period";
import { useSettings } from "@/lib/settings";
import { KEY_COUNTRIES } from "@/lib/topics";

// History pop-up: click any figure on the Economy pages (World grid cell, Economy now row,
// Markets and Currencies rows) to see its whole history in a pop-up chart, with ranges, the key
// countries beside it, events, the high, low and average, its source and when it is next out.
// Any page opens it with openHistory({...}); HistoryHost (mounted once in the layout) shows it.
// Hovering a cell shows its recent line first (Settings › Economy: preview on hover).

export type HistoryAsk = {
  indicator: string; entity: string; name: string; label?: string; unit?: string; decimals?: number | null;
  source?: string; next?: { date: string; title: string; estimated: boolean } | null; note?: string;
  good?: string | null; // which way is better: "up", "down" or a target ("2"), drawn as a target line
};

export const HISTORY_EVENT = "wm-history";
const EVENT = HISTORY_EVENT;

export function openHistory(ask: HistoryAsk) {
  if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent<HistoryAsk>(EVENT, { detail: ask }));
}

let indicatorCache: Promise<Map<string, Indicator>> | null = null;
export function indicatorsById(): Promise<Map<string, Indicator>> {
  if (!indicatorCache) {
    indicatorCache = api.indicators().then((xs) => new Map(xs.map((i) => [i.indicator_id, i])))
      .catch((e) => { indicatorCache = null; throw e; });
  }
  return indicatorCache;
}

const RANGES: [string, number | null][] = [["1Y", 1], ["2Y", 2], ["5Y", 5], ["10Y", 10], ["All", null]];

// The period `k` steps after p, at p's own pace: "2024-11" + 2 -> "2025-01", "2024-Q4" + 1 -> "2025-Q1", "2024" + 1 -> "2025".
function stepAfter(p: string, k: number): string {
  let m = /^(\d{4})-Q([1-4])$/.exec(p);
  if (m) { const n = +m[1] * 4 + (+m[2] - 1) + k; return `${Math.floor(n / 4)}-Q${(n % 4) + 1}`; }
  m = /^(\d{4})-(\d{2})$/.exec(p);
  if (m) { const n = +m[1] * 12 + (+m[2] - 1) + k; return `${Math.floor(n / 12)}-${String((n % 12) + 1).padStart(2, "0")}`; }
  m = /^(\d{4})$/.exec(p);
  return m ? String(+m[1] + k) : p;
}

// "2024-05" -> "2023-05": the same period a year before.
function yearBefore(p: string): string {
  return p.replace(/^(\d{4})/, (y) => String(+y - 1));
}

type Mode = "level" | "year";

export function Popup({ ask, onClose }: { ask: HistoryAsk; onClose: () => void }) {
  const [ind, setInd] = useState<Indicator | null | undefined>(undefined);
  const [range, setRange] = useState<number | null>(10);
  const [others, setOthers] = useState<string[]>([]);
  const [events, setEvents] = useState(true);
  const [mode, setMode] = useState<Mode>("level");
  const [rows, setRows] = useState<SeriesRow[] | null>(null);
  useEffect(() => {
    let live = true;
    indicatorsById().then((m) => live && setInd(m.get(ask.indicator) ?? null)).catch(() => live && setInd(null));
    return () => { live = false; };
  }, [ask.indicator]);
  const ids = useMemo(() => [ask.entity, ...others.filter((o) => o !== ask.entity)], [ask.entity, others]);
  // The whole record once; ranges zoom the chart rather than fetch again.
  useEffect(() => {
    let live = true;
    setRows(null);
    api.series(ask.indicator, ids).then((r) => live && setRows(r)).catch(() => live && setRows([]));
    return () => { live = false; };
  }, [ask.indicator, ids]);
  const evRows = useChartEvents(events ? [ask.entity] : [], "recession,episode");
  const [fcOn, setFcOn] = useState(true);
  const unit = ask.unit ?? ind?.unit ?? "";
  const dec = ask.decimals ?? ind?.decimals ?? 1;
  const names = useMemo(() => new Map<string, string>([[ask.entity, ask.name], ...KEY_COUNTRIES.map((k) => [k.id, k.name] as [string, string])]), [ask.entity, ask.name]);
  // Points per country, oldest first, as level or change on a year ago.
  const lines = useMemo(() => {
    const out = new Map<string, [string, number][]>();
    for (const id of ids) {
      const pts = (rows ?? []).filter((r) => r.entity_id === id && r.value != null && r.status !== "P")
        .sort((a, b) => px(a.period) - px(b.period)).map((r) => [r.period, r.value] as [string, number]);
      if (mode === "year") {
        const by = new Map(pts);
        out.set(id, pts.flatMap(([p, v]) => { const b = by.get(yearBefore(p));
          return b == null ? [] : [[p, unit === "percent" || unit.startsWith("%") ? v - b : b ? 100 * (v / b - 1) : NaN] as [string, number]]; })
          .filter(([, v]) => Number.isFinite(v)));
      } else out.set(id, pts);
    }
    return out;
  }, [rows, ids, mode, unit]);
  const main = lines.get(ask.entity) ?? [];
  // Our forecast for the next periods (6 months, 4 quarters or 3 years): the app's statistical
  // forecast run on this series step by step, with its 80% range.
  const [fc, setFc] = useState<{ period: string; mean: number; lo: number; hi: number }[] | null>(null);
  const fcKey = mode === "level" && fcOn && main.length >= 8 ? `${ask.indicator}:${ask.entity}:${main[main.length - 1][0]}:${main.length}` : "";
  useEffect(() => {
    if (!fcKey) { setFc(null); return; }
    let live = true;
    const pts = main.slice(-120);
    const last = pts[pts.length - 1][0];
    const horizon = /-Q/.test(last) ? 4 : /^\d{4}-\d{2}$/.test(last) ? 6 : 3;
    send<{ points: ForecastPoint[] }>("POST", "/forecast/values", { years: pts.map((_, i) => i), values: pts.map((p) => p[1]), horizon, unit })
      .then((r) => live && setFc((r.points ?? []).slice(0, horizon).map((x, i) => ({ period: stepAfter(last, i + 1), mean: x.mean, lo: x.lo80, hi: x.hi80 }))))
      .catch(() => live && setFc(null));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fcKey]);
  // Ranges count back from the newest figure, so an old series still fills the chart.
  const from = range == null || !main.length ? null : px(main[main.length - 1][0]) - range;
  const shown = from == null ? main : main.filter(([p]) => px(p) >= from);
  const stats = useMemo(() => {
    if (!shown.length) return null;
    let hi = shown[0], lo = shown[0], sum = 0;
    for (const p of shown) { if (p[1] > hi[1]) hi = p; if (p[1] < lo[1]) lo = p; sum += p[1]; }
    return { hi, lo, avg: sum / shown.length, first: main[0], last: shown[shown.length - 1] };
  }, [shown, main]);
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  const vunit = mode === "year" ? (unit === "percent" || unit.startsWith("%") ? "points" : "percent") : unit;
  const f = (v: number) => mode === "year" ? `${v > 0 ? "+" : ""}${v.toFixed(Math.max(1, Math.min(2, dec)))}${vunit === "percent" ? "%" : " pt"}` : formatValue(v, unit, dec);
  const target = mode === "level" && ask.good && !["up", "down"].includes(ask.good) && !Number.isNaN(Number(ask.good)) ? Number(ask.good) : null;
  const title = ask.label ?? ind?.name ?? ask.indicator;
  const option = (): EChartsOption => {
    const base = chrome();
    const colors = entityColors(ids);
    const ink = cssVar("--ink"), muted = cssVar("--muted"), hot = "#e8590c";
    const bands = evRows.filter((e) => e.end_date && e.entity_id === ask.entity).map((e) => [
      { xAxis: px(e.start_date.slice(0, 7)), name: e.title, itemStyle: { color: "rgba(255,74,28,0.10)" } }, { xAxis: px(e.end_date!.slice(0, 7)) }]);
    const series: SeriesOption[] = ids.map((id, i) => {
      const pts = lines.get(id) ?? [];
      const isMain = id === ask.entity;
      return {
        type: "line", id, name: names.get(id) ?? id, showSymbol: false, smooth: false,
        data: pts.map(([p, v]) => [px(p), v]),
        lineStyle: { width: isMain ? 2.6 : 1.6, color: isMain && !FIXED_ENTITY[id] ? ink : colors[i] },
        itemStyle: { color: isMain && !FIXED_ENTITY[id] ? ink : colors[i] },
        endLabel: { show: true, formatter: () => `${names.get(id) ?? id} ${pts.length ? f(pts[pts.length - 1][1]) : ""}`, color: isMain ? ink : muted, fontSize: 11 },
        emphasis: { focus: "series" },
        ...(isMain ? {
          markPoint: stats ? { symbol: "circle", symbolSize: 8, label: { position: "right", color: ink, fontSize: 11, formatter: (p: { name: string }) => p.name },
            data: [{ name: `high ${f(stats.hi[1])}`, coord: [px(stats.hi[0]), stats.hi[1]], itemStyle: { color: hot } },
              { name: `low ${f(stats.lo[1])}`, coord: [px(stats.lo[0]), stats.lo[1]], itemStyle: { color: cssVar("--c-usa") || "#1f5fbf" } }] } : undefined,
          markLine: { symbol: "none", silent: true, label: { position: "insideEndTop", color: muted, fontSize: 11 },
            data: [
              ...(stats ? [{ yAxis: stats.avg, name: "average", lineStyle: { type: "dotted" as const, color: muted, opacity: 0.7 }, label: { formatter: `average ${f(stats.avg)}`, position: "insideStartTop" as const } }] : []),
              ...(target != null ? [{ yAxis: target, name: "target", lineStyle: { type: "dashed" as const, color: muted }, label: { formatter: `target ${f(target)}` } }] : []),
              ...(mode === "year" ? [{ yAxis: 0, lineStyle: { type: "solid" as const, color: cssVar("--axis"), opacity: 0.8 }, label: { show: false } }] : []),
            ] },
          markArea: bands.length ? { silent: true, label: { show: false }, data: bands as never } : undefined,
        } : {}),
      } as SeriesOption;
    });
    if (fc && fc.length && main.length) {
      const last = main[main.length - 1];
      const start: [number, number] = [px(last[0]), last[1]];
      series.push(
        { type: "line", id: "fc-lo", name: "forecast low", data: [start, ...fc.map((x) => [px(x.period), x.lo])], stack: "fc", lineStyle: { opacity: 0 },
          showSymbol: false, silent: true, tooltip: { show: false } } as SeriesOption,
        { type: "line", id: "fc-band", name: "80% range", data: [[start[0], 0], ...fc.map((x) => [px(x.period), x.hi - x.lo])], stack: "fc",
          lineStyle: { opacity: 0 }, areaStyle: { color: ink, opacity: 0.08 }, showSymbol: false, silent: true, tooltip: { show: false } } as SeriesOption,
        { type: "line", id: "fc", name: "Our forecast", data: [start, ...fc.map((x) => [px(x.period), x.mean])], showSymbol: false,
          lineStyle: { type: "dashed", width: 2, color: ink, opacity: 0.75 }, itemStyle: { color: ink },
          endLabel: { show: true, formatter: () => `forecast ${f(fc[fc.length - 1].mean)}`, color: muted, fontSize: 11 } } as SeriesOption,
      );
    }
    return {
      ...base,
      animation: false,
      grid: { left: 8, right: 110, top: 18, bottom: 46, containLabel: true },
      legend: { show: false },
      yAxis: { type: "value", scale: true, axisLabel: { color: muted, formatter: (v: number) => mode === "year" || unit === "percent" ? `${v}%`.replace("%", vunit === "points" ? "" : "%") : compact(v) },
        splitLine: { lineStyle: { color: cssVar("--grid") } } },
      tooltip: { ...(base.tooltip as object), trigger: "axis",
        formatter: (ps: unknown) => {
          const list = ps as { seriesName: string; value: [number, number]; color: string }[];
          if (!list.length) return "";
          return `<b>${xLabel(list[0].value[0])}</b><br/>` + list.map((p) => `<span style="color:${p.color}">●</span> ${p.seriesName}: <b>${f(p.value[1])}</b>`).join("<br/>");
        } },
      dataZoom: [{ type: "slider", height: 18, bottom: 6, startValue: from ?? undefined, labelFormatter: (v: number) => xLabel(v), filterMode: "weakFilter" },
        { type: "inside", startValue: from ?? undefined, filterMode: "weakFilter" }],
      series,
    };
  };
  const latest = main[main.length - 1];
  return (
    <div className="find-big-back" onClick={onClose}>
      <div className="find-big card history-pop" role="dialog" aria-modal="true" aria-label={`${title}, ${ask.name}`} onClick={(e) => e.stopPropagation()}>
        <header className="history-head">
          <span><b>{title}</b>, {ask.name}</span>
          <span className="small muted">{latest ? `${f(latest[1])} · ${periodWords(latest[0])}` : ""}
            <button className="close-x" onClick={onClose} aria-label="Close" title="Close (Esc)" style={{ marginLeft: 8 }}>×</button></span>
        </header>
        <div className="chips-row history-tools">
          {RANGES.map(([l, y]) => <button key={l} className={`chip${range === y ? " on" : ""}`} onClick={() => setRange(y)}>{l}</button>)}
          <span style={{ flex: 1 }} />
          <button className={`chip${mode === "level" ? " on" : ""}`} onClick={() => setMode("level")}>Level</button>
          <button className={`chip${mode === "year" ? " on" : ""}`} onClick={() => setMode("year")}>Change on a year ago</button>
          {KEY_COUNTRIES.filter((k) => k.id !== ask.entity).map((k) => (
            <button key={k.id} className={`chip${others.includes(k.id) ? " on" : ""}`}
              onClick={() => setOthers(others.includes(k.id) ? others.filter((x) => x !== k.id) : [...others, k.id].slice(-3))}>+ {k.name}</button>))}
          <button className={`chip${events ? " on" : ""}`} onClick={() => setEvents(!events)} title="Recessions and big episodes as shaded bands">Recessions</button>
          <button className={`chip${fcOn ? " on" : ""}`} onClick={() => setFcOn(!fcOn)} disabled={mode !== "level"}
            title="The app's statistical forecast of the next periods, dashed, with its 80% range shaded">Forecast</button>
        </div>
        {(ind === undefined || rows === null) && <p className="muted" style={{ padding: "0 14px" }}>Loading…</p>}
        {rows !== null && !main.length && <p className="small muted" style={{ padding: "0 14px" }}>No figures stored for {ask.name} yet.</p>}
        {rows !== null && main.length > 0 && (
          <EChart key={`${mode}-${range}-${ids.join(",")}-${evRows.length}-${fc?.length ?? 0}`} option={option} height={340} label={`${title}, ${ask.name}`} />
        )}
        {stats && (
          <p className="small history-stats">
            Over {range == null ? "the whole record" : `${range} year${range > 1 ? "s" : ""}`}: high <b>{f(stats.hi[1])}</b> ({periodWords(stats.hi[0])}),
            low <b>{f(stats.lo[1])}</b> ({periodWords(stats.lo[0])}), average <b>{f(stats.avg)}</b>. Record from {periodWords(stats.first[0])}.
            {fc && fc.length > 0 && <> Our forecast for {periodWords(fc[fc.length - 1].period)}: <b>{f(fc[fc.length - 1].mean)}</b>{" "}
              (80% range {f(fc[fc.length - 1].lo)} to {f(fc[fc.length - 1].hi)}).</>}
          </p>
        )}
        <footer className="history-foot small">
          {ask.source && <>{ask.source} · </>}
          {ask.next && <>Next out {new Date(`${ask.next.date}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" })}
            {ask.next.estimated ? " (estimated)" : ""} · </>}
          {ask.note && <>{ask.note} · </>}
          <Link href={`/indicator/${ask.indicator}?entities=${ids.join(",")}`} onClick={onClose}>Open full chart</Link>
          {" · "}<Link href={`/economy/${ask.entity}`} onClick={onClose}>{ask.name} economy</Link>
          {" · "}<AskButton title={`${title}, ${ask.name}`} indicator={ask.indicator} entity={ask.entity} parts={() => [{ key: "data", kind: "data",
            label: `${title}, ${ask.name} (${mode === "year" ? "change on a year ago" : unit})`, text: main.map(([p, v]) => `${p},${v}`).join("\n") }]} />
        </footer>
      </div>
    </div>
  );
}

export default function HistoryHost() {
  const [ask, setAsk] = useState<HistoryAsk | null>(null);
  useEffect(() => {
    const on = (e: Event) => setAsk((e as CustomEvent<HistoryAsk>).detail);
    window.addEventListener(EVENT, on);
    return () => window.removeEventListener(EVENT, on);
  }, []);
  const close = useCallback(() => setAsk(null), []);
  return ask ? <Popup ask={ask} onClose={close} /> : null;
}

// Hover preview: a small line of the recent points beside the pointer after a short pause.
// Returns handlers to spread on the hovered element and the floating element to render.
export function useHoverPreview() {
  const s = useSettings();
  const [show, setShow] = useState<{ x: number; y: number; points: [string, number][]; text: string } | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const on = s.econ_hover_preview !== false;
  const bind = (points: [string, number][], text: string) => on && points.length > 1 ? {
    onMouseEnter: (e: React.MouseEvent) => {
      const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => setShow({ x: r.left, y: r.bottom + 4, points, text }), 300);
    },
    onMouseLeave: () => { if (timer.current) clearTimeout(timer.current); setShow(null); },
  } : {};
  const el = show ? (
    <div className="card" role="tooltip" style={{ position: "fixed", left: Math.min(show.x, (typeof window !== "undefined" ? window.innerWidth : 1200) - 240),
      top: show.y, zIndex: 50, padding: "6px 8px", pointerEvents: "none", boxShadow: "0 2px 8px rgba(0,0,0,.15)" }}>
      <MiniLine points={show.points} />
      <div className="small muted">{show.text} · click for full history</div>
    </div>
  ) : null;
  return { bind, el };
}

function MiniLine({ points, width = 220, height = 60 }: { points: [string, number][]; width?: number; height?: number }) {
  const xs = points.map((p) => px(p[0])), vs = points.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), lo = Math.min(...vs), hi = Math.max(...vs);
  const pts = points.map((p, i) => `${(((xs[i] - x0) / (x1 - x0 || 1)) * (width - 4) + 2).toFixed(1)},${(height - 2 - ((p[1] - lo) / (hi - lo || 1)) * (height - 4)).toFixed(1)}`).join(" ");
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true">
      <polyline points={pts} fill="none" stroke="var(--accent, #1f5fbf)" strokeWidth="1.6" />
    </svg>
  );
}
