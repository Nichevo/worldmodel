"use client";

import * as echarts from "echarts";
import { useEffect, useRef, useState } from "react";
import { pageLabel } from "@/lib/menu";
import { toast } from "@/lib/ai";
import { csvText, fileName, saveText, saveUrl } from "@/lib/download";
import { saveSettings, useSettings } from "@/lib/settings";
import { canRecord, startRecording } from "@/lib/record";
import { PinDialog } from "@/components/whatsnew/Dialogs";

// Thin wrapper: one ECharts instance per element, resized with its box, and
// redrawn when the colour scheme changes (options are built from CSS variables).
type Props = {
  option: () => echarts.EChartsOption;
  height?: number | string;
  label: string;
  onReady?: (chart: echarts.ECharts) => void; // for callers that dispatch highlights or listen to events
  // "merge" updates the drawn chart in place, so points glide to new values instead of
  // being redrawn from scratch (which replays the entry animation on every change).
  update?: "replace" | "merge";
};

// Axis names and the page number of a long legend in the theme's own ink; the library's greys are lost on a dark page.
function inTheme(o: echarts.EChartsOption): echarts.EChartsOption {
  const ink = getComputedStyle(document.documentElement).getPropertyValue("--ink-2").trim() || "#52514e";
  type Axis = { nameTextStyle?: object }; type Legend = { pageTextStyle?: object };
  const each = <T extends object>(x: T | T[] | undefined, fn: (y: T) => T) => (Array.isArray(x) ? x.map(fn) : x && fn(x));
  const axis = (a: Axis) => ({ ...a, nameTextStyle: { color: ink, ...a.nameTextStyle } });
  return { ...o, ...(o.xAxis ? { xAxis: each(o.xAxis as Axis, axis) } : {}), ...(o.yAxis ? { yAxis: each(o.yAxis as Axis, axis) } : {}),
    ...(o.legend ? { legend: each(o.legend as Legend, (l) => ({ ...l, pageTextStyle: { color: ink, ...l.pageTextStyle } })) } : {}) } as echarts.EChartsOption;
}

// Names of the lines go above the chart unless it says otherwise (the library's own place for them is the bottom, on top of the
// axis), and in one row with arrows when they need more rows than the chart leaves free above its lines.
function legendOnTop(o: echarts.EChartsOption, width: number): echarts.EChartsOption {
  if (!o.legend) return o;
  const grid = Array.isArray(o.grid) ? o.grid[0] : o.grid;
  const rows = Math.max(1, Math.floor((typeof grid?.top === "number" ? grid.top : 60) / 22));
  const series = Array.isArray(o.series) ? o.series : o.series ? [o.series] : [];
  const put = (l: echarts.LegendComponentOption): echarts.LegendComponentOption => {
    if (l.show === false || l.orient === "vertical") return l;
    const names = (l.data ?? [...new Set(series.map((x) => x.name))]).map((n) => String(typeof n === "object" && n ? n.name ?? "" : n ?? "")).filter(Boolean);
    const long = names.reduce((n, x) => n + x.length * 6.5 + 42, 0) > width * rows;
    const at = "top" in l || "bottom" in l ? l : { ...l, top: 0 };
    return long && !l.type && at.bottom === undefined ? { ...at, type: "scroll" } as echarts.LegendComponentOption : at;
  };
  return { ...o, legend: Array.isArray(o.legend) ? o.legend.map(put) : put(o.legend) };
}

export default function EChart({ option, height = 300, label, onReady, update = "replace" }: Props) {
  const el = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.ECharts | null>(null);

  useEffect(() => {
    if (!el.current) return;
    chart.current = echarts.init(el.current, undefined, { renderer: "svg" });
    onReady?.(chart.current);
    const ro = new ResizeObserver(() => chart.current?.resize());
    ro.observe(el.current);
    return () => {
      ro.disconnect();
      chart.current?.dispose();
      chart.current = null;
    };
  }, []);

  useEffect(() => {
    const draw = () => chart.current?.setOption(inTheme(legendOnTop(option(), el.current?.clientWidth || 600)), update === "merge" ? { replaceMerge: ["series"] } : { notMerge: true });
    draw();
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    mq.addEventListener("change", draw);
    return () => mq.removeEventListener("change", draw);
  }, [option, update]);

  const [menu, setMenu] = useState(false);
  const [pin, setPin] = useState(false);
  const bg = () => getComputedStyle(document.documentElement).getPropertyValue("--surface").trim() || "#fff";
  return (
    // The box takes the height, so a chart asked to fill its parent ("100%") gets a real height.
    <div className="echart-box" style={{ height }}>
      <div ref={el} style={{ width: "100%", height: "100%" }} role="img" aria-label={label} />
      <button type="button" className="echart-more" aria-label={`Save or share: ${label}`} title="Save as a picture or figures, copy a link"
        aria-expanded={menu} onClick={() => setMenu(!menu)}>⋯</button>
      {menu && <ChartMenu chart={chart} label={label} close={() => setMenu(false)} pin={() => setPin(true)} />}
      {pin && <PinDialog card={{ kind: "page", title: `${pageLabel(window.location.pathname, window.location.search)}: ${label}`.slice(0, 160),
        href: window.location.pathname + window.location.search }}
        picture={async () => chart.current?.getDataURL({ type: "png", pixelRatio: 1, backgroundColor: bg() }) ?? null} onClose={() => setPin(false)} />}
    </div>
  );
}

// The figures a drawn chart holds, as rows: by category when it has a category axis, by name for
// pies and bars without an axis, else one row per point (series, x, y).
export function chartRows(chart: echarts.ECharts): { header: string[]; rows: (string | number | null)[][] } {
  const opt = chart.getOption() as { xAxis?: { type?: string; data?: unknown[] }[]; yAxis?: { type?: string; data?: unknown[] }[];
    series?: { name?: string; type?: string; data?: unknown[] }[] };
  const series = (opt.series ?? []).filter((s) => Array.isArray(s.data));
  const val = (d: unknown): unknown => (d && typeof d === "object" && !Array.isArray(d) && "value" in d ? (d as { value: unknown }).value : d);
  const cell = (v: unknown): string | number | null => (v === null || v === undefined || v === "-" ? null : typeof v === "number" ? v : String(v));
  const cats = opt.xAxis?.[0]?.type === "category" ? opt.xAxis[0].data : opt.yAxis?.[0]?.type === "category" ? opt.yAxis[0].data : undefined;
  if (cats?.length && series.every((s) => !Array.isArray(val(s.data![0])))) {
    return { header: ["", ...series.map((s, i) => s.name || `Series ${i + 1}`)],
      rows: cats.map((c, i) => [cell(val(c)), ...series.map((s) => cell(val(s.data![i])))]) };
  }
  const rows: (string | number | null)[][] = [];
  for (const [i, s] of series.entries()) {
    for (const d of s.data!) {
      const v = val(d);
      const name = d && typeof d === "object" && !Array.isArray(d) && "name" in d ? String((d as { name: unknown }).name) : "";
      if (Array.isArray(v)) rows.push([s.name || `Series ${i + 1}`, ...v.slice(0, 3).map(cell)]);
      else rows.push([s.name || `Series ${i + 1}`, name, cell(v)]);
    }
  }
  return { header: ["series", "x", "y"], rows };
}

function ChartMenu({ chart, label, close, pin }: { chart: React.RefObject<echarts.ECharts | null>; label: string; close: () => void; pin: () => void }) {
  const s = useSettings();
  const name = fileName(label).slice(0, 80) || "chart";
  const run = (fn: () => void | Promise<void>) => async () => {
    try { await fn(); } catch (e) { toast(`Could not do that: ${String((e as Error).message ?? e)}`); }
    close();
  };
  const ink = () => getComputedStyle(document.documentElement).getPropertyValue("--surface").trim() || "#fff";
  return (
    <div className="echart-menu" role="menu" onMouseLeave={close}>
      <button role="menuitem" onClick={run(() => {
        const c = chart.current;
        if (c) saveUrl(c.getDataURL({ type: "png", pixelRatio: 2, backgroundColor: ink(), excludeComponents: ["dataZoom"] }), `${name}.png`);
      })}>Save as a picture (PNG)</button>
      <button role="menuitem" onClick={run(() => {
        const c = chart.current;
        if (!c) return;
        const t = chartRows(c);
        saveText(csvText(t.header, t.rows), `${name}.csv`);
      })}>Save the figures (CSV)</button>
      <button role="menuitem" onClick={run(async () => {
        const c = chart.current;
        if (!c) return;
        const t = chartRows(c);
        await navigator.clipboard.writeText([t.header, ...t.rows].map((r) => r.map((v) => v ?? "").join("\t")).join("\n"));
        toast("Figures copied: paste into Excel or a sheet");
      })}>Copy the figures</button>
      <button role="menuitem" onClick={run(async () => {
        await navigator.clipboard.writeText(window.location.href);
        toast("Link to this view copied");
      })}>Copy a link to this view</button>
      <button role="menuitem" onClick={run(async () => {
        const href = window.location.pathname + window.location.search;
        const favs = s.favourites ?? [];
        if (favs.some((f) => f.href === href)) { toast("This view is already in your favourites"); return; }
        const n = `${pageLabel(window.location.pathname, window.location.search)}: ${label}`.slice(0, 80);
        await saveSettings({ favourites: [...favs, { name: n, href }] });
        toast(`In Mine > Favourites: ${n}`);
      })}>Add this view to favourites</button>
      {canRecord() ? <button role="menuitem" onClick={run(() => recordChart(chart.current, label, name))}>Record it drawing itself (video)</button> : null}
      <button role="menuitem" onClick={run(pin)}>Pin to a board…</button>
      <div className="echart-money small" title="Money figures on every page (Settings > Money); the page reloads">
        Money in{" "}
        {([["usd", "US$"], ["nzd", "NZ$"], ["ppp", "PPP $"]] as const).map(([v, t]) => (
          <button key={v} role="menuitemradio" aria-checked={(s.money_unit ?? "usd") === v} className={(s.money_unit ?? "usd") === v ? "on" : ""}
            onClick={run(async () => { await saveSettings({ money_unit: v }); window.location.reload(); })}>{t}</button>
        ))}
      </div>
    </div>
  );
}

// A short video of the chart drawing itself in from left to right. The page's charts are drawn as SVG, so a copy
// is drawn on a hidden canvas the same size, animated slowly, and recorded (lib/record).
async function recordChart(c: echarts.ECharts | null, label: string, name: string) {
  if (!c) return;
  const dom = c.getDom();
  const box = document.createElement("div");
  box.style.cssText = `position:fixed;left:-20000px;top:0;width:${dom.clientWidth}px;height:${dom.clientHeight}px`;
  document.body.appendChild(box);
  const tmp = echarts.init(box, undefined, { renderer: "canvas", devicePixelRatio: 2 });
  try {
    const opt = c.getOption() as echarts.EChartsOption;
    const rec = startRecording(box, { title: label }, `${name} video`);
    tmp.setOption({ ...opt, animation: true, animationDuration: 3500, animationEasing: "linear", animationDurationUpdate: 0 });
    await new Promise((r) => setTimeout(r, 4300));
    await rec.stop();
    toast("Video saved to your downloads");
  } finally {
    tmp.dispose();
    box.remove();
  }
}
