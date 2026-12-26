"use client";

// Compare > Two periods: one country or group's figures averaged over two spans of years (or the
// five years before and after one of its events), the change, and its rank among a peer group in each.

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import CountryChoice from "@/components/CountryChoice";
import EChart from "@/components/EChart";
import Grid from "@/components/Grid";
import type { EChartsOption } from "echarts";
import { analysis, type Periods, type PeriodRow } from "@/lib/analysis";
import { api, type EventRow, type SeriesRow } from "@/lib/api";
import { cssVar } from "@/lib/colors";
import { formatValue } from "@/lib/format";

const SPAN_KINDS = new Set(["recession", "crisis", "election", "coup", "conflict", "disaster", "episode", "notable", "independence"]);

type Props = { entity: string; a: string; b: string; event: string; peers: string;
  set: (p: Partial<{ entity: string; a: string; b: string; event: string; peers: string }>) => void };

function Span({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  const [x, y] = value.split("-").map(Number);
  const year = (v: number, i: 0 | 1) => {
    const n = [x, y];
    n[i] = v;
    if (n[0] > n[1]) n[1 - i] = v;
    onChange(`${n[0]}-${n[1]}`);
  };
  return (
    <label>
      {label}{" "}
      <input type="number" min={1800} max={2100} value={x} style={{ width: 70 }} onChange={(e) => year(Number(e.target.value), 0)} />
      {" to "}
      <input type="number" min={1800} max={2100} value={y} style={{ width: 70 }} onChange={(e) => year(Number(e.target.value), 1)} />
    </label>
  );
}

export default function TwoPeriods({ entity, a, b, event, peers, set }: Props) {
  const [got, setGot] = useState<Periods | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [events, setEvents] = useState<EventRow[]>([]);
  const [pick, setPick] = useState<string | null>(null);
  const [rows, setRows] = useState<SeriesRow[]>([]);
  const mode = event ? "event" : "years";

  useEffect(() => {
    setError(null);
    analysis.periods({ entity, a, b, event: event || undefined, peers: peers || "oecd" })
      .then((p) => { setGot(p); setPick((k) => (k && p.rows.some((r) => r.indicator_id === k) ? k : p.rows[0]?.indicator_id ?? null)); })
      .catch((e) => { setGot(null); setError(String(e.message || e)); });
  }, [entity, a, b, event, peers]);
  useEffect(() => {
    api.events({ entities: [entity] }).then((l) => setEvents(l.filter((r) => SPAN_KINDS.has(r.kind)).reverse())).catch(() => setEvents([]));
  }, [entity]);
  useEffect(() => {
    if (!pick || !got) return;
    api.series(pick, [got.entity]).then((r) => setRows(r.filter((x) => x.status !== "P"))).catch(() => setRows([]));
  }, [pick, got]);

  const row = got?.rows.find((r) => r.indicator_id === pick);
  const option = useMemo(() => (): EChartsOption => {
    if (!got || !row) return {};
    const [a0, a1] = got.a;
    const [b0, b1] = got.b;
    const pts = rows.map((r) => [Number(r.period.slice(0, 4)), r.value] as [number, number]).sort((p, q) => p[0] - q[0]);
    const lo = Math.min(a0, ...pts.map((p) => p[0])), hi = Math.max(b1, ...pts.map((p) => p[0]));
    const shade = (x0: number, x1: number, name: string, col: string) => [
      { xAxis: x0 - 0.5, name, itemStyle: { color: col, opacity: 0.12 }, label: { color: cssVar("--ink-2"), fontSize: 11 } },
      { xAxis: x1 + 0.5 },
    ];
    return ({
      grid: { left: 50, right: 20, top: 30, bottom: 30 },
      xAxis: { type: "value", min: Math.max(lo, a0 - 10), max: Math.min(hi, b1 + 10), axisLabel: { formatter: (v: number) => String(v) } },
      yAxis: { type: "value", scale: true, axisLabel: { color: cssVar("--ink-2") } },
      tooltip: { trigger: "axis", valueFormatter: (v: unknown) => formatValue(Number(v), row.unit, row.decimals ?? 1) },
      series: [{
        type: "line", name: row.name, data: pts, showSymbol: false, lineStyle: { color: cssVar("--ink"), width: 2 }, itemStyle: { color: cssVar("--ink") },
        markArea: { silent: true, data: [shade(a0, a1, "First", cssVar("--series-2")), shade(b0, b1, "Second", cssVar("--series-1"))] },
        markLine: { silent: true, symbol: "none", label: { formatter: (p: { name: string }) => p.name, color: cssVar("--ink-2") }, data: [
          ...(row.a === null ? [] : [[{ coord: [a0 - 0.5, row.a], name: "average" }, { coord: [a1 + 0.5, row.a] }]]),
          ...(row.b === null ? [] : [[{ coord: [b0 - 0.5, row.b], name: "average" }, { coord: [b1 + 0.5, row.b] }]]),
        ], lineStyle: { type: "dashed", color: cssVar("--ink-2") } },
      }],
    }) as EChartsOption;
  }, [got, row, rows]);

  const spanText = (s: [number, number]) => (s[0] === s[1] ? `${s[0]}` : `${s[0]}–${s[1]}`);
  const rank = (r: number | null, of: number) => (r === null ? <span className="muted">–</span> : <>{r} <span className="muted">of {of}</span></>);
  const tone = (r: PeriodRow) => (r.good === null ? "" : r.good ? "good" : "bad");

  return (
    <Grid>
      <div className="controls">
        <CountryChoice value={entity} onChange={(id) => set({ entity: id, event: "" })} />
        <div className="seg small" role="group" aria-label="How to pick the periods">
          <button className={mode === "years" ? "on" : ""} aria-pressed={mode === "years"} onClick={() => set({ event: "" })}>Two spans of years</button>
          <button className={mode === "event" ? "on" : ""} aria-pressed={mode === "event"} disabled={!events.length}
            title={events.length ? "Five years before and after one of its events" : "No events stored for this one"}
            onClick={() => set({ event: events[0]?.event_id ?? "" })}>Before and after an event</button>
        </div>
        {mode === "years" ? <>
          <Span label="First" value={a} onChange={(v) => set({ a: v })} />
          <Span label="Second" value={b} onChange={(v) => set({ b: v })} />
        </> : (
          <label>Event{" "}
            <select value={event} onChange={(e) => set({ event: e.target.value })} style={{ maxWidth: 360 }}>
              {events.map((r) => <option key={r.event_id} value={r.event_id}>{r.start_date.slice(0, 4)} · {r.title}</option>)}
            </select>
          </label>
        )}
        <CountryChoice label="Rank among" groups="only" value={peers || "oecd"} onChange={(id) => set({ peers: id })} />
      </div>
      {error && <p className="error">{error}</p>}
      {got && (
        <div className="card">
          <h3>{got.name}: {spanText(got.a)} against {spanText(got.b)}{got.event ? <span className="ink-2"> · around {got.event}</span> : null}</h3>
          <table>
            <thead><tr>
              <th>Figure</th><th className="num">{spanText(got.a)}</th><th className="num">{spanText(got.b)}</th><th className="num">Change</th>
              <th className="num">Rank among {got.peers_name ?? "peers"}</th>
            </tr></thead>
            <tbody>
              {got.rows.map((r) => (
                <tr key={r.indicator_id} className={r.indicator_id === pick ? "on" : ""} onClick={() => setPick(r.indicator_id)} style={{ cursor: "pointer" }}>
                  <td>{r.name} <span className="muted small">{r.unit}</span></td>
                  <td className="num">{r.a === null ? <span className="muted">no data</span> : formatValue(r.a, r.unit, r.decimals ?? 1)}
                    {r.a !== null && r.a_years.length < 3 ? <span className="muted small" title="Years with a value"> ({r.a_years.length} yr)</span> : null}</td>
                  <td className="num">{r.b === null ? <span className="muted">no data</span> : formatValue(r.b, r.unit, r.decimals ?? 1)}
                    {r.b !== null && r.b_years.length < 3 ? <span className="muted small" title="Years with a value"> ({r.b_years.length} yr)</span> : null}</td>
                  <td className={`num ${tone(r)}`}>{r.change === null ? "–" : `${r.change > 0 ? "+" : ""}${formatValue(r.change, r.unit, r.decimals ?? 1)}`}
                    {r.good !== null && <span className="small"> {r.good ? "better" : "worse"}</span>}</td>
                  <td className="num">{rank(r.rank_a, r.of_a)} → {rank(r.rank_b, r.of_b)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {row && <>
            <h4 style={{ marginBottom: 0 }}>{row.name} <span className="muted small">(click a row to change)</span></h4>
            <EChart option={option} height={260} label={`${row.name} with both periods shaded`} />
          </>}
          <p className="caption">
            Averages of the years with a value in each span. Better or worse uses each figure&apos;s usual direction
            (change it in <Link href="/settings#discover">Settings</Link>). Ranks count only members of {got.peers_name ?? "the peer group"} with a value in that span.
            {got.event && " Around an event: the five years before it against the five years after, leaving out the year itself."}
          </p>
        </div>
      )}
    </Grid>
  );
}
