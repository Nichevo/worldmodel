"use client";

// Story steps whose content is typed into the story, or worked out by a reader's sliders:
// a timeline of milestones, bars of typed-in figures (trial results), and a what-if.

import { useCallback, useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import EChart from "@/components/EChart";
import { Frame, notLoaded, type Props } from "@/components/story/Frame";
import { api, type SeriesRow } from "@/lib/api";
import { chrome, linesOption } from "@/lib/charts";
import { cssVar } from "@/lib/colors";
import { fmtOf, type Step, type WhatIfData } from "@/lib/story";

// ---------------------------------------------------------------- timeline
export function TimelineStep(p: Props & { step: Extract<Step, { kind: "timeline" }> }) {
  const st = p.step;
  const items = [...st.items].sort((a, b) => a.year - b.year);
  return (
    <Frame {...p} sentence={st.say} data={items.map((x) => `${x.year},"${x.label}"${x.note ? `,"${x.note}"` : ""}`).join("\n")}>
      <ol className="story-timeline">
        {items.map((x, i) => (
          <li key={i}>
            <span className="yr">{x.year}</span>
            {x.url ? <a href={x.url} target="_blank" rel="noreferrer">{x.label}</a> : <strong>{x.label}</strong>}
            {x.note && <div className="note">{x.note}</div>}
          </li>
        ))}
      </ol>
    </Frame>
  );
}

// ---------------------------------------------------------------- typed-in figures as bars
export function FiguresStep(p: Props & { step: Extract<Step, { kind: "figures" }> }) {
  const st = p.step;
  const option = useCallback((): EChartsOption => {
    const c = chrome();
    const bars = [...st.bars].reverse(); // first at the top
    const groups = [...new Set(st.bars.map((b) => b.group ?? ""))];
    const colours = [cssVar("--story") || p.colour, cssVar("--good"), cssVar("--series-3")];
    const narrow = typeof window !== "undefined" && window.innerWidth < 640; // phones: narrower labels
    const lw = narrow ? 140 : 255;
    return { ...c, grid: { left: lw + 15, right: 70, top: 8, bottom: 8, containLabel: false },
      xAxis: { type: "value", show: false, max: (v: { max: number; min: number }) => Math.max(Math.abs(v.min), Math.abs(v.max)) * 1.1,
        min: (v: { max: number; min: number }) => (v.min < 0 ? -Math.max(Math.abs(v.min), Math.abs(v.max)) * 1.1 : 0) },
      yAxis: { type: "category", data: bars.map((b) => b.label), inverse: false,
        axisLabel: { color: cssVar("--ink"), width: lw, overflow: "break", fontSize: narrow ? 11 : 12, lineHeight: 15 }, axisLine: { show: false }, axisTick: { show: false } },
      tooltip: { ...(c.tooltip as object), trigger: "item", formatter: (x: unknown) => { const b = bars[(x as { dataIndex: number }).dataIndex];
        return `${b.label}<br/><b>${b.value > 0 ? "+" : ""}${b.value}${st.unit}</b>${b.note ? `<br/>${b.note}` : ""}`; } },
      series: [{ type: "bar", barMaxWidth: 26,
        data: bars.map((b) => ({ value: Math.abs(b.value), itemStyle: { color: colours[Math.max(0, groups.indexOf(b.group ?? "")) % colours.length], borderRadius: 3 } })),
        label: { show: true, position: "right", color: cssVar("--ink"), fontWeight: 600,
          formatter: (x: unknown) => { const v = bars[(x as { dataIndex: number }).dataIndex].value; return `${v > 0 ? "+" : ""}${v}${st.unit}`; } } }],
    } as EChartsOption;
  }, [st, p.colour]);
  return (
    <Frame {...p} sentence={st.say} data={st.bars.map((b) => `"${b.label}",${b.value}${st.unit}${b.note ? `,"${b.note}"` : ""}`).join("\n")}>
      <EChart option={option} height={Math.max(200, 46 * st.bars.length + 20)} label={p.title} />
      <ul className="caption" style={{ margin: "6px 0 0", paddingLeft: 18 }}>
        {st.bars.filter((b) => b.note || b.url).map((b, i) => (
          <li key={i}>{b.url ? <a href={b.url} target="_blank" rel="noreferrer">{b.label}</a> : b.label}{b.note ? `: ${b.note}` : ""}</li>
        ))}
      </ul>
      {st.caption && <p className="caption">{st.caption}</p>}
    </Frame>
  );
}

// ---------------------------------------------------------------- what-if
// A place's yearly change over the trend years (a straight line through them, least squares).
export function trendPerYear(pts: [number, number][]): number | null {
  if (pts.length < 2) return null;
  const n = pts.length, mx = pts.reduce((a, q) => a + q[0], 0) / n, my = pts.reduce((a, q) => a + q[1], 0) / n;
  const sxx = pts.reduce((a, q) => a + (q[0] - mx) ** 2, 0);
  return sxx ? pts.reduce((a, q) => a + (q[0] - mx) * (q[1] - my), 0) / sxx : null;
}

// Both paths from a place's latest estimate: the trend carried on, and the trend with the change.
export function whatIfPaths(last: { year: number; value: number }, trend: number, to: number,
  model: (base: number, years: number, v: Record<string, number>) => number, v: Record<string, number>) {
  const without: [number, number][] = [], withIt: [number, number][] = [];
  for (let y = last.year + 1; y <= to; y++) {
    const base = Math.max(0, last.value + trend * (y - last.year));
    without.push([y, base]);
    withIt.push([y, Math.max(0, model(base, y - last.year, v))]);
  }
  return { without, with: withIt };
}

export function WhatIfStep(p: Props & { step: Extract<Step, { kind: "whatif" }> }) {
  const st = p.step;
  const ind = p.inds.get(st.indicator);
  const [rows, setRows] = useState<SeriesRow[] | null>(null);
  const [who, setWho] = useState(st.entities[0].id);
  const [v, setV] = useState<Record<string, number>>(() => Object.fromEntries(st.sliders.map((s) => [s.id, s.value])));
  useEffect(() => {
    api.series(st.indicator, st.entities.map((e) => e.id), st.trendFrom).then(setRows).catch(() => setRows([]));
  }, [st.indicator, st.entities, st.trendFrom]);
  const d = useMemo((): WhatIfData | null => {
    if (!rows || !ind) return null;
    const mine = rows.filter((r) => r.entity_id === who && r.status === "E").map((r) => [+r.period, r.value] as [number, number]).sort((a, b) => a[0] - b[0]);
    const last = mine.at(-1);
    const trend = trendPerYear(mine.filter(([y]) => y >= st.trendFrom && y <= st.trendTo));
    if (!last || trend === null) return null;
    const paths = whatIfPaths({ year: last[0], value: last[1] }, trend, st.to, st.model, v);
    return { entity: st.entities.find((e) => e.id === who)!, last: { year: last[0], value: last[1] }, trend, to: st.to, ...paths, v, fmt: fmtOf(ind) };
  }, [rows, ind, who, v, st]);
  const option = useCallback((): EChartsOption => {
    if (!rows || !d || !ind) return {};
    const mk = (pts: [number, number][], id: string, status: "E" | "P") => pts.map(([y, val]) => ({ entity_id: who, indicator_id: id, period: String(y), value: val,
      status, source_id: "", vintage: "", is_aggregate: false, coverage: null } as SeriesRow));
    const seen = rows.filter((r) => r.entity_id === who && r.status === "E");
    const join = mk([[d.last.year, d.last.value]], "", "E");
    const o = linesOption([
      { id: "measured", name: "Estimated so far", unit: ind.unit, decimals: ind.decimals, rows: seen },
      { id: "without", name: "Trend carried on", unit: ind.unit, decimals: ind.decimals, rows: [...join, ...mk(d.without, "without", "P")] },
      { id: "with", name: "With the drugs", unit: ind.unit, decimals: ind.decimals, rows: [...join, ...mk(d.with, "with", "P")] },
    ], [d.entity]);
    const cols = [p.colour, cssVar("--muted"), cssVar("--forecast")];
    o.series = (o.series as { id?: string; name?: string; color?: string; endLabel?: object }[]).map((x) => {
      const k = ["measured", "without", "with"].findIndex((id) => String(x.name ?? x.id ?? "").endsWith(`|${id}`));
      return k >= 0 ? { ...x, color: cols[k], endLabel: x.endLabel ? { ...x.endLabel, color: cols[k] } : undefined } : x;
    }) as typeof o.series;
    return o;
  }, [rows, d, ind, who, p.colour]);
  if (!ind || (rows && !rows.length)) return <Frame {...p} sentence={null} data="" missing={notLoaded([ind?.name ?? st.indicator])} />;
  const data = d ? [`${d.entity.name}: latest ${d.last.year} ${d.last.value.toFixed(1)}; trend ${d.trend.toFixed(2)} a year (${st.trendFrom}-${st.trendTo})`,
    `Sliders: ${st.sliders.map((s) => `${s.label} ${v[s.id]}${s.unit}`).join("; ")}`,
    "Year,trend carried on,with the change", ...d.without.map(([y, a], i) => `${y},${a.toFixed(2)},${d.with[i][1].toFixed(2)}`)].join("\n") : "";
  return (
    <Frame {...p} sentence={d ? st.say(d) : null} data={data}>
      <div className="story-whatif no-print">
        <label htmlFor={`wi-${p.i}-who`}>Place
          <select id={`wi-${p.i}-who`} value={who} onChange={(e) => setWho(e.target.value)}>
            {st.entities.map((e) => <option key={e.id} value={e.id}>{e.name}</option>)}
          </select>
        </label>
        {st.sliders.map((s) => (
          <label key={s.id} htmlFor={`wi-${p.i}-${s.id}`}>{s.label}: <strong>{v[s.id]}{s.unit}</strong>
            <input id={`wi-${p.i}-${s.id}`} type="range" min={s.min} max={s.max} step={s.step} value={v[s.id]}
              onChange={(e) => setV((o) => ({ ...o, [s.id]: +e.target.value }))} />
          </label>
        ))}
      </div>
      {d && <EChart option={option} height={360} label={p.title} />}
      {d && <div className="story-tiles" style={{ marginTop: 10 }}>
        {st.tiles(d).map((t, i) => <div key={i} className="story-tile"><span className="value">{t.value}</span><span className="label">{t.label}</span></div>)}
      </div>}
      <p className="caption">Dotted lines are a what-if worked out on this page from {ind.name.toLowerCase()} and the sliders, not a published forecast.
        The trend is the straight line through {st.trendFrom} to {st.trendTo}, before the drugs.</p>
    </Frame>
  );
}
