"use client";

import { useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import EChart from "@/components/EChart";
import { cssVar } from "@/lib/colors";
import { fmtNum, type Result } from "@/lib/query";

// A query's rows as a chart: bars of one figure (biggest 40), or one figure against another as dots.
// Grouped results with two group columns stack the second inside the first.
export default function ResultChart({ result }: { result: Result }) {
  const nums = result.columns.filter((c) => c.kind === "num");
  const texts = result.columns.filter((c) => c.kind !== "num");
  const [y, setY] = useState((nums.find((c) => c.key !== "t:count") ?? nums[0])?.key ?? "");
  const [x, setX] = useState("");
  const overTime = result.spec.list === "years" && !result.spec.group.length;
  const [kind, setKind] = useState<"bars" | "dots" | "lines">(overTime ? "lines" : "bars");
  const yc = nums.find((c) => c.key === y) ?? nums.find((c) => c.key !== "t:count") ?? nums[0];
  const xc = nums.find((c) => c.key === x);
  const groupCols = texts.filter((c) => c.key.startsWith("g:"));
  const stacked = groupCols.length >= 2;

  const option = useMemo(() => (): EChartsOption => (((): unknown => {
    const ink = cssVar("--ink-2"), grid = cssVar("--grid");
    const fmt = (v: number) => fmtNum(v, yc?.decimals ?? 1);
    const axis = { axisLabel: { color: ink }, splitLine: { lineStyle: { color: grid } } };
    if (!yc) return {};
    if (kind === "lines" && overTime) {
      // one line per place across the years listed; years the filters dropped show as gaps
      const years = [...new Set(result.rows.map((r) => Number(r.year)))].sort((a, b) => a - b);
      const all = years.length ? Array.from({ length: years[years.length - 1] - years[0] + 1 }, (_, i) => years[0] + i) : [];
      const places = [...new Set(result.rows.map((r) => String(r.name)))];
      return {
        grid: { left: 70, right: 20, top: 30, bottom: 40 }, legend: { top: 0, textStyle: { color: ink } },
        tooltip: { trigger: "axis", valueFormatter: (v: number) => fmt(v) },
        xAxis: { type: "category", data: all.map(String), axisLabel: { color: ink } },
        yAxis: { type: "value", ...axis, axisLabel: { color: ink, formatter: fmt } },
        series: places.map((p, i) => {
          const at = new Map(result.rows.filter((r) => String(r.name) === p).map((r) => [Number(r.year), r[yc.key] as number]));
          return { type: "line", name: p, connectNulls: false, symbolSize: 6, itemStyle: { color: cssVar(`--series-${(i % 8) + 1}`) },
            data: all.map((y) => (typeof at.get(y) === "number" ? at.get(y) : null)) };
        }),
      };
    }
    if (kind === "dots" && xc) {
      const pts = result.rows.filter((r) => typeof r[xc.key] === "number" && typeof r[yc.key] === "number")
        .map((r) => ({ value: [r[xc.key] as number, r[yc.key] as number], name: String(r.name ?? r[texts[0]?.key] ?? r._id) }));
      return {
        grid: { left: 70, right: 20, top: 20, bottom: 50 },
        tooltip: { formatter: (p: { name: string; value: number[] }) => `${p.name}<br>${xc.label}: ${fmtNum(p.value[0])}<br>${yc.label}: ${fmt(p.value[1])}` },
        xAxis: { type: "value", name: xc.label, nameLocation: "middle", nameGap: 30, ...axis, axisLabel: { color: ink, formatter: (v: number) => fmtNum(v) } },
        yAxis: { type: "value", name: yc.label, ...axis, axisLabel: { color: ink, formatter: fmt } },
        series: [{ type: "scatter", data: pts, itemStyle: { color: cssVar("--series-1") }, symbolSize: 8,
          label: { show: pts.length <= 30, position: "right", formatter: "{b}", color: ink, fontSize: 10 } }],
      };
    }
    if (stacked) {
      const [a, b] = groupCols;
      const outer = [...new Set(result.rows.map((r) => String(r[a.key] ?? "–")))];
      const inner = [...new Set(result.rows.map((r) => String(r[b.key] ?? "–")))];
      const totals = outer.map((o) => result.rows.filter((r) => String(r[a.key] ?? "–") === o).reduce((s, r) => s + (Number(r[yc.key]) || 0), 0));
      const order = outer.map((o, i) => [o, totals[i]] as const).sort((p, q) => q[1] - p[1]).slice(0, 30).map((p) => p[0]);
      return {
        grid: { left: 140, right: 30, top: 40, bottom: 30 }, legend: { type: "scroll", top: 0, textStyle: { color: ink } },
        tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
        xAxis: { type: "value", ...axis, axisLabel: { color: ink, formatter: fmt } },
        yAxis: { type: "category", data: order, inverse: true, axisLabel: { color: ink } },
        series: inner.map((n, i) => ({ type: "bar", stack: "all", name: n, itemStyle: { color: cssVar(`--series-${(i % 8) + 1}`) },
          data: order.map((o) => {
            const r = result.rows.find((r) => String(r[a.key] ?? "–") === o && String(r[b.key] ?? "–") === n);
            return r && typeof r[yc.key] === "number" ? r[yc.key] : null;
          }) })),
      };
    }
    const label = texts[0];
    const rows = result.rows.filter((r) => typeof r[yc.key] === "number")
      .sort((p, q) => (q[yc.key] as number) - (p[yc.key] as number)).slice(0, 40);
    return {
      grid: { left: 150, right: 70, top: 10, bottom: 30 },
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v: number) => fmt(v) },
      xAxis: { type: "value", ...axis, axisLabel: { color: ink, formatter: fmt } },
      yAxis: { type: "category", inverse: true, data: rows.map((r) => String(r[label?.key ?? "name"] ?? r._id)), axisLabel: { color: ink, width: 140, overflow: "truncate" } },
      series: [{ type: "bar", data: rows.map((r) => r[yc.key] as number), itemStyle: { color: cssVar("--series-1") },
        label: { show: true, position: "right", color: ink, formatter: (p: { value: number }) => fmt(p.value) } }],
    };
  })() as EChartsOption), [result, yc, xc, kind, stacked, groupCols, texts]);

  if (!nums.length) return <p className="ink-2">This query has no figures to chart. Add a figure to Show, or a total.</p>;
  const n = stacked ? Math.min(30, new Set(result.rows.map((r) => String(r[groupCols[0].key]))).size)
    : Math.min(40, result.rows.length);
  return (
    <div>
      <div className="chips-row">
        <label className="small">Chart{" "}
          <select value={kind} onChange={(e) => setKind(e.target.value as "bars" | "dots" | "lines")}>
            {overTime && <option value="lines">Over the years</option>}
            <option value="bars">{stacked ? "Stacked bars" : "Bars"}</option>
            {nums.length > 1 && <option value="dots">One figure against another</option>}
          </select>
        </label>
        <label className="small">{kind === "dots" ? "Up" : "Figure"}{" "}
          <select value={yc?.key} onChange={(e) => setY(e.target.value)}>
            {nums.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
          </select>
        </label>
        {kind === "dots" && (
          <label className="small">Across{" "}
            <select value={xc?.key ?? ""} onChange={(e) => setX(e.target.value)}>
              <option value="">Choose…</option>
              {nums.filter((c) => c.key !== yc?.key).map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
            </select>
          </label>
        )}
        {kind === "bars" && result.rows.length > 40 && !stacked && <span className="ink-3 small">The biggest 40 of {result.rows.length.toLocaleString()}.</span>}
      </div>
      <EChart key={`${kind}${stacked}`} option={option} height={kind === "dots" || kind === "lines" ? 420 : Math.max(220, n * 22 + 60)} label={`Chart of ${result.title}`} />
    </div>
  );
}
