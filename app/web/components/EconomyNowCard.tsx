"use client";

import Link from "next/link";
import { Fragment, useEffect, useMemo, useState } from "react";
import ChartCard from "@/components/ChartCard";
import { openHistory, useHoverPreview } from "@/components/HistoryPopup";
import Help from "@/components/Help";
import { api, type EconFigure, type EconNow, type Indicator } from "@/lib/api";
import { formatValue, dayText } from "@/lib/format";
import { periodWords, px } from "@/lib/period";
import { KEY_COUNTRIES } from "@/lib/topics";

// Economy now: a country's latest economic figures (GDP, labour, prices, money, trade, currency,
// government, business, consumer, housing), each with the month or quarter it is for, the one
// before, the change, the last two years as a small line and the next release date. Monthly
// sources first (OECD short-term indicators, World Bank monitor, BIS), yearly ones to fall back on.
// "Chart" puts a figure on a month-by-month chart with the key countries beside it.

export function Spark({ points, width = 110, height = 22 }: { points: [string, number][]; width?: number; height?: number }) {
  if (points.length < 2) return null;
  const xs = points.map((p) => px(p[0])), vs = points.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), lo = Math.min(...vs), hi = Math.max(...vs);
  const pts = points.map((p, i) => `${(((xs[i] - x0) / (x1 - x0 || 1)) * (width - 2) + 1).toFixed(1)},${(height - 1 - ((p[1] - lo) / (hi - lo || 1)) * (height - 2)).toFixed(1)}`).join(" ");
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true">
      <polyline points={pts} fill="none" stroke="var(--ink-2)" strokeWidth="1.3" strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={pts.split(" ").pop()!.split(",")[0]} cy={pts.split(" ").pop()!.split(",")[1]} r="2" fill="var(--ink)" />
    </svg>
  );
}

export function changeText(f: { change: number | null; change_kind: "pt" | "pct"; unit: string; decimals: number | null }, value = f.change): string {
  if (value == null) return "";
  const arrow = value > 0 ? "▲" : value < 0 ? "▼" : "";
  const n = Math.abs(value);
  if (f.change_kind === "pct") return `${arrow} ${n.toFixed(n < 10 ? 1 : 0)}%`;
  if (n >= 1000 && !f.unit.startsWith("%") && f.unit !== "percent") return `${arrow} ${formatValue(n, f.unit, 0)}`; // jobs, dollars
  const pts = f.unit === "%" || f.unit.startsWith("%") || f.unit === "percent" ? " pt" : "";
  return `${arrow} ${n.toFixed(Math.max(1, Math.min(2, f.decimals ?? 1)))}${pts}`;
}

// Blue when the change is the good way for this figure, orange when not; up blue, down orange when
// the figure has no better direction.
function changeColour(f: EconFigure): string | undefined {
  const c = f.change ?? 0;
  if (!c) return undefined;
  let good = c > 0;
  if (f.good === "down") good = c < 0;
  else if (f.good && f.good !== "up" && !Number.isNaN(Number(f.good)) && f.previous) {
    const t = Number(f.good);
    good = Math.abs(f.latest.value - t) < Math.abs(f.previous.value - t);
  }
  return good ? "var(--pos, #174a9c)" : "var(--neg, #a8460a)";
}

const DAY = (d: string) => dayText(d, { year: false });

export default function EconomyNowCard({ entity, name, indicators }: { entity: string; name: string; indicators: Map<string, Indicator> }) {
  const [data, setData] = useState<EconNow | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState("Key figures");
  const [picked, setPicked] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setData(null);
    api.economyNow(entity).then((d) => live && setData(d)).catch((e) => live && setError(String(e.message || e)));
    return () => { live = false; };
  }, [entity]);
  const tabs = useMemo(() => ["Key figures", "All", ...(data?.groups ?? []).map((g) => g.name)], [data]);
  const rows = useMemo(() => {
    const out: { group: string; f: EconFigure }[] = [];
    for (const g of data?.groups ?? []) for (const f of g.figures) {
      if (tab === "All" || tab === g.name || (tab === "Key figures" && f.key)) out.push({ group: g.name, f });
    }
    return out;
  }, [data, tab]);
  const chartFig = rows.find((r) => r.f.id === picked)?.f ?? (data?.groups ?? []).flatMap((g) => g.figures).find((f) => f.id === picked) ?? null;
  const chartInd = chartFig ? indicators.get(chartFig.indicator_id) : undefined;
  const others = KEY_COUNTRIES.filter((k) => k.id !== entity).slice(0, 3);
  const thisYear = new Date().getFullYear();
  const hover = useHoverPreview();
  const history = (f: EconFigure) => openHistory({ indicator: f.indicator_id, entity, name, label: f.label, unit: f.unit, decimals: f.decimals,
    source: f.source, good: f.good, next: f.next ? { date: f.next.date, title: f.next.title, estimated: f.next.estimated } : null });

  return (
    <div className="card" id="economy-now">
      <h3>Economy now <Help note="economy_now" /></h3>
      {error && <p className="small error">{error}</p>}
      {!data && !error && <p className="small muted">Loading…</p>}
      {data && data.count === 0 && (
        <p className="small ink-2">No economic figures for {name} yet. A refresh loads the OECD&apos;s and World Bank&apos;s monthly figures
          (Settings › Economy: monthly economic figures).</p>
      )}
      {data && data.count > 0 && (
        <>
          <div className="chips-row" role="group" aria-label="Group">
            {tabs.map((t) => (
              <button key={t} className={`chip${tab === t ? " on" : ""}`} onClick={() => setTab(t)}>{t}</button>
            ))}
          </div>
          <div style={{ overflowX: "auto" }}>
            <table className="summary-table">
              <thead>
                <tr><th>Figure</th><th className="num">Latest</th><th>For</th><th className="num">Before</th><th className="num">Change</th>
                  <th>Last two years</th><th>Next out</th><th>Source</th><th /></tr>
              </thead>
              <tbody>
                {rows.map(({ group, f }, i) => (
                  <Fragment key={f.id}>
                    {(tab === "All" || tab === "Key figures") && (i === 0 || rows[i - 1].group !== group) && (
                      <tr key={`g-${group}`}><td colSpan={9} className="small muted" style={{ fontWeight: 600, paddingTop: 10 }}>{group}</td></tr>
                    )}
                    <tr className={picked === f.id ? "selected" : undefined}
                      title={`${f.name}${f.year_ago ? `. A year before (${periodWords(f.year_ago.period)}): ${formatValue(f.year_ago.value, f.unit, f.decimals ?? 1)}` : ""}`}>
                      <td><Link href={`/indicator/${f.indicator_id}?entities=${entity}`}>{f.label}</Link></td>
                      <td className="num" style={{ cursor: "pointer" }} onClick={() => history(f)} {...hover.bind(f.spark, f.label)}>
                        <button className="link" style={{ color: "inherit" }} aria-label={`${f.label}: history`}
                          onClick={(e) => { e.stopPropagation(); history(f); }}><b>{formatValue(f.latest.value, f.unit, f.decimals ?? 1)}</b></button></td>
                      <td className={`small ${f.stale ? "warn" : "muted"}`} title={f.stale ? "More than three years old" : undefined}>{periodWords(f.latest.period)}</td>
                      <td className="num small muted">{f.previous ? formatValue(f.previous.value, f.unit, f.decimals ?? 1) : ""}</td>
                      <td className="num small" style={{ color: changeColour(f) }}>{changeText(f)}</td>
                      <td style={{ cursor: "pointer" }} onClick={() => history(f)} title="Whole history"><Spark points={f.spark} /></td>
                      <td className="small muted">{f.next ? <span title={`${f.next.title}${f.next.period ? `, ${f.next.period}` : ""}${f.next.estimated ? " (estimated date)" : ""}`}>{DAY(f.next.date)}{f.next.estimated ? "?" : ""}</span> : ""}</td>
                      <td className="small muted">{f.source}</td>
                      <td><button className="small" onClick={() => setPicked(picked === f.id ? null : f.id)} aria-label={`Chart ${f.label}`}>{picked === f.id ? "Hide" : "Chart"}</button></td>
                    </tr>
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
          {chartFig && chartInd && (
            <div style={{ marginTop: 12 }}>
              <h4 style={{ margin: "0 0 4px" }}>{chartFig.label}{chartFig.freq !== "A" ? ", month by month" : ""}</h4>
              <ChartCard indicator={chartInd} entities={[{ id: entity, name }, ...others]} start={thisYear - 6} height={300} />
            </div>
          )}
          {chartFig && !chartInd && <p className="small muted">This figure&apos;s indicator is switched off in the menus; open it from its name.</p>}
          <p className="caption">
            Click a value or its line for the whole history. Hover a row for the figure a year before. Change is from the period before. Monthly where the country publishes monthly,
            quarterly or yearly otherwise. Every country side by side: <Link href="/economy?tab=grid">World grid</Link>. Everything on {name}&apos;s economy, with findings:{" "}
            <Link href={`/economy/${entity}`}>full economy page</Link>.
            {data.missing.length > 0 && ` Not available for ${name}: ${data.missing.map((m) => (/^[A-Z][a-z]/.test(m.label) ? m.label[0].toLowerCase() + m.label.slice(1) : m.label)).join(", ")}.`}
          </p>
        </>
      )}
      {hover.el}
    </div>
  );
}
