"use client";

// Forecasts > NZ visitors and trade: overseas visitor arrivals and goods trade by sea for the months Stats NZ has not
// published yet, from flights landing and tonnes through the ports, each with how it did in its back-test.
import { useEffect, useState } from "react";
import CardAsk from "@/components/CardAsk";
import type * as echarts from "echarts";
import EChart from "@/components/EChart";
import { openAsk } from "@/lib/ai";
import { get } from "@/lib/api";

type NowRow = { t: string; o: string; h: number; f: number; lo: number; hi: number; base: { usual: number }; why: string[] };
type Measure = {
  measure: string; label: string; unit: string; driver: string; last: string | null; actual: [string, number][];
  driver_series?: never; backtest: { t: string; f: number; a: number; lo: number; hi: number; usual: number; how: string }[];
  now: NowRow[]; score: { n: number; rel: number | null; skill: number | null; cover: number | null; usual_rel: number | null };
  missing: string | null;
};

const big = (v: number, unit: string) => unit === "NZ$" ? `NZ$${(v / 1e9).toFixed(2)} billion` : `${Math.round(v).toLocaleString()} ${unit}`;
const month = (ym: string) => new Date(`${ym}-01T00:00:00`).toLocaleDateString(undefined, { month: "long", year: "numeric" });

function MeasureCard({ m }: { m: Measure }) {
  if (m.missing) return <div className="card"><h3>{m.label}</h3><p className="muted small">{m.missing}.</p></div>;
  const s = m.score;
  const xs = [...new Set([...m.actual.map((a) => a[0]), ...m.now.map((n) => n.t)])].sort();
  const bt = new Map(m.backtest.map((b) => [b.t, b]));
  const now = new Map(m.now.map((n) => [n.t, n]));
  const act = new Map(m.actual);
  const scale = m.unit === "NZ$" ? 1e9 : 1000;
  const v = (x: number | undefined) => (x === undefined ? null : Math.round((x / scale) * 100) / 100);
  const option = (): echarts.EChartsOption => ({
    grid: { left: 50, right: 16, top: 24, bottom: 40 }, tooltip: { trigger: "axis" },
    legend: { bottom: 0, data: ["Published", "Nowcast then (back-test)", "Nowcast now"] },
    xAxis: { type: "category", data: xs },
    yAxis: { type: "value", name: m.unit === "NZ$" ? "NZ$ billion" : "thousand", scale: true },
    series: [
      { name: "Published", type: "line", data: xs.map((x) => v(act.get(x))), symbol: "none", lineStyle: { width: 2 } },
      { name: "Nowcast then (back-test)", type: "line", data: xs.map((x) => v(bt.get(x)?.f)), symbol: "circle", symbolSize: 4, lineStyle: { type: "dotted" } },
      { name: "Nowcast now", type: "line", data: xs.map((x) => v(now.get(x)?.f)), symbol: "diamond", symbolSize: 10, lineStyle: { width: 0 } },
    ],
  });
  return (
    <div className="card">
      <div className="card-head"><h3>{m.label}</h3>
        <CardAsk onAsk={() => openAsk({ title: `NZ nowcast: ${m.label}`, parts: [
          { key: "data", kind: "data", label: "Nowcasts", text: m.now.map((n) => `${n.t}: ${big(n.f, m.unit)} (80% ${big(n.lo, m.unit)} to ${big(n.hi, m.unit)}); ${n.why.join("; ")}`).join("\n") || "none" },
          { key: "score", kind: "data", label: "Back-test", text: `Typical miss ${s.rel !== null ? (100 * s.rel).toFixed(1) : "?"}% vs simple guess ${s.usual_rel !== null ? (100 * s.usual_rel).toFixed(1) : "?"}% over ${s.n} months` }] })} /></div>
      {m.now.length ? m.now.map((n) => (
        <div key={n.t} className="nzc-now">
          <div><b>{month(n.t)}</b>: <span className="call-big">{big(n.f, m.unit)}</span>
            <span className="muted small"> likely {big(n.lo, m.unit)} to {big(n.hi, m.unit)} · simple guess {big(n.base.usual, m.unit)}</span></div>
          <div className="small muted">{n.why.join(" · ")}</div>
        </div>
      )) : <p className="muted small">Nothing to nowcast: Stats NZ has published up to {m.last ? month(m.last) : "?"}, or {m.driver} for later months are not in yet.</p>}
      <EChart option={option} height={240} label={`${m.label} chart`} />
      <p className="small">
        {s.n ? <>Made again for each of the last {s.n} months, one month before the figure: its typical miss was <b>{s.rel !== null ? (100 * s.rel).toFixed(1) : "–"}%</b>,
          against <b>{s.usual_rel !== null ? (100 * s.usual_rel).toFixed(1) : "–"}%</b> for the simple guess (same month last year, grown as the last three months grew)
          {s.skill !== null && <> — {s.skill > 0 ? `${Math.round(100 * s.skill)}% smaller` : `${Math.round(-100 * s.skill)}% bigger`}</>}.
          {s.cover !== null && <> {Math.round(100 * s.cover)}% of figures landed inside the likely range (aim: about 80%).</>}</>
          : <>Not enough months yet to check it against the published figures.</>}
      </p>
    </div>
  );
}

export default function NzNowcasts() {
  const [d, setD] = useState<{ measures: Measure[] } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { get<{ measures: Measure[] }>("/outlook/nz-nowcasts").then(setD).catch((e) => setErr(String(e))); }, []);
  if (err) return <p className="error">{err}</p>;
  if (!d) return <p className="muted">Working it out…</p>;
  return <div className="cards-2">{d.measures.map((m) => <MeasureCard key={m.measure} m={m} />)}</div>;
}
