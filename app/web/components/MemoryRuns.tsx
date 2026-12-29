"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import EChart from "@/components/EChart";
import { api, type MemoryRun, type MemoryRuns } from "@/lib/api";
import { chrome } from "@/lib/charts";
import { cssVar, seriesColor } from "@/lib/colors";
import { timeText } from "@/lib/format";

// Data status > Refreshes: the memory each refresh and build used (var/reports/memory, written by the pipeline as
// it runs), per stage, with DuckDB's share and the free memory left on the PC. Only a run well over its usual, or
// one that left the PC short, gets a note.
const GB = 1024 ** 3;
const gb = (b: number | null | undefined) => (b === null || b === undefined ? "–" : `${(b / GB).toFixed(b < 10 * GB ? 1 : 0)} GB`);
const took = (s: number | null | undefined) => (s === null || s === undefined ? "" : s < 90 ? `${Math.round(s)} s`
  : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`);
const when = (iso: string | null) => timeText(iso, { year: "auto" });
const STATE: Record<MemoryRun["state"], string> = {
  finished: "Finished", failed: "Failed", stopped: "Stopped (Ctrl+C)", running: "Running now", "stopped partway": "Stopped partway",
};

/** One line on Data status when the newest runs had a run worth a look; nothing otherwise. */
export function MemoryNote() {
  const [d, setD] = useState<MemoryRuns | null>(null);
  useEffect(() => { api.memoryRuns().then(setD).catch(() => setD(null)); }, []);
  if (!d?.note) return null;
  return (
    <p className="warn-note small" style={{ marginBottom: 12 }}>
      Memory: the {d.note.label.toLowerCase()} of {when(d.note.started_at)} {d.note.words}.{" "}
      <Link href="/data#memory">See which part used it</Link>
    </p>
  );
}

function TimeChart({ run }: { run: MemoryRun }) {
  const pts = run.points ?? [];
  const option = useCallback((): EChartsOption => {
    const base = chrome();
    const line = (name: string, i: 1 | 2 | 3, color: string, dashed = false) => ({
      type: "line" as const, name, showSymbol: false, lineStyle: { width: 2, color, type: dashed ? ("dashed" as const) : ("solid" as const) },
      itemStyle: { color }, data: pts.filter((p) => p[i] !== null).map((p) => [p[0] / 60, (p[i] as number) / GB]),
    });
    return {
      ...base,
      grid: { left: 8, right: 16, top: 34, bottom: 8, containLabel: true },
      legend: { top: 0, left: 0, icon: "roundRect", itemWidth: 12, itemHeight: 8, textStyle: { color: cssVar("--ink-2") } },
      tooltip: { ...(base.tooltip as object), trigger: "axis", confine: true,
        axisPointer: { type: "line" },
        formatter: (ps: unknown) => {
          const list = ps as { seriesName: string; value: [number, number]; marker: string }[];
          if (!list.length) return "";
          return `${took(list[0].value[0] * 60)} in<br/>` + list.map((p) => `${p.marker}${p.seriesName}: ${p.value[1].toFixed(1)} GB`).join("<br/>");
        } },
      xAxis: { type: "value", min: 0, name: "minutes", nameLocation: "end", axisLabel: { color: cssVar("--muted") },
        axisLine: { lineStyle: { color: cssVar("--axis") } }, splitLine: { show: false } },
      yAxis: { type: "value", min: 0, axisLabel: { color: cssVar("--muted"), formatter: (v: number) => `${v} GB` }, splitLine: { lineStyle: { color: cssVar("--grid") } } },
      series: [
        line("This run", 1, seriesColor(0)),
        ...(pts.some((p) => p[2] !== null) ? [line("DuckDB's share", 2, seriesColor(1))] : []),
        ...(pts.some((p) => p[3] !== null) ? [line("Free on the PC", 3, cssVar("--muted"), true)] : []),
      ],
    };
  }, [pts]);
  if (pts.length < 2) return <p className="small muted">Too short a run for a line over time.</p>;
  return <EChart option={option} height={200} label="Memory over the run, with DuckDB's share and the memory free on the PC" />;
}

function Stages({ run }: { run: MemoryRun }) {
  const [all, setAll] = useState(false);
  const stages = run.stages ?? [];
  if (!stages.length) return null;
  const top = Math.max(1, ...stages.map((s) => s.peak));
  const shown = all ? stages : stages.slice(0, 12);
  return (
    <div style={{ marginTop: 10 }}>
      <h4 style={{ margin: "6px 0" }}>Most memory in use, by part of the run</h4>
      <div className="mem-stages">
        {shown.map((s) => (
          <div className="mem-stage" key={s.name} title={`${s.name}: ${gb(s.peak)} at most${s.peak_db !== null ? `, DuckDB ${gb(s.peak_db)}` : ""}; ${took(s.seconds)}`}>
            <span className="small">{s.name}{s.running ? " (now)" : ""}</span>
            <span className="mem-bar"><i style={{ width: `${(s.peak / top) * 100}%`, background: seriesColor(0) }}>
              {s.peak_db !== null && s.peak > 0 && <b style={{ width: `${Math.min(100, (s.peak_db / s.peak) * 100)}%`, background: seriesColor(1) }} />}
            </i></span>
            <span className="small ink-2" style={{ whiteSpace: "nowrap" }}>
              {gb(s.peak)}{s.peak_db !== null ? ` (DuckDB ${gb(s.peak_db)})` : ""} · {took(s.seconds)}
              {s.with?.length ? <span className="muted"> · with {s.with.join(", ")} alongside</span> : null}
            </span>
          </div>
        ))}
      </div>
      {stages.length > 12 && <button className="link small" onClick={() => setAll(!all)}>{all ? "Show the 12 largest" : `Show all ${stages.length}`}</button>}
      <p className="caption">
        <span className="swatch-inline" style={{ background: seriesColor(0) }} /> the whole run (Python, the downloads and DuckDB together){" "}
        <span className="swatch-inline" style={{ background: seriesColor(1), marginLeft: 12 }} /> DuckDB's share, where it could be read
        (not inside dbt, which opens its own). Sources skipped in under a second are left out.
      </p>
    </div>
  );
}

function Models({ run }: { run: MemoryRun }) {
  const [all, setAll] = useState(false);
  const models = run.models ?? [];
  if (!models.length) return null;
  const shown = all ? models : models.slice(0, 10);
  return (
    <div style={{ marginTop: 10 }}>
      <h4 style={{ margin: "6px 0" }}>Data models (dbt), most memory in use while each ran</h4>
      <table className="small">
        <thead><tr><th>Model or test</th><th className="num">Took</th><th className="num">Highest</th><th className="num">DuckDB</th><th className="num">Ran beside</th></tr></thead>
        <tbody>
          {shown.map((m) => (
            <tr key={m.name}>
              <td>{m.name}{m.running ? <span className="muted"> (running when last noted)</span> : null}</td>
              <td className="num">{took(m.seconds)}</td>
              <td className="num">{gb(m.peak)}</td>
              <td className="num">{gb(m.peak_db)}</td>
              <td className="num">{m.alongside}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {models.length > 10 && <button className="link small" onClick={() => setAll(!all)}>{all ? "Show the 10 largest" : `Show ${models.length}`}</button>}
      <p className="caption">dbt runs up to 4 models at once, so a model's figure is the whole run's while it ran: a long model that ran
        beside others shares their memory. One that ran alone shows its own.</p>
    </div>
  );
}

export default function MemoryCard() {
  const [d, setD] = useState<MemoryRuns | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [pick, setPick] = useState<string | null>(null);
  const [run, setRun] = useState<MemoryRun | null>(null);
  const [kind, setKind] = useState("");
  const load = useCallback(() => api.memoryRuns().then((x) => { setD(x); setErr(null); }).catch((e) => setErr(String(e.message || e))), []);
  useEffect(() => { load(); }, [load]);
  const running = !!d?.runs.some((r) => r.state === "running");
  useEffect(() => {
    if (!running) return;
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  }, [running, load]);
  useEffect(() => {
    if (!d) return;
    const file = pick ?? d.newest?.file ?? null;
    if (!file) { setRun(null); return; }
    if (!pick && d.newest) { setRun(d.newest); return; }
    api.memoryRun(file).then(setRun).catch(() => setRun(null));
  }, [d, pick]);
  const kinds = useMemo(() => [...new Set((d?.runs ?? []).map((r) => r.label))], [d]);
  if (err) return <div className="card" id="memory"><h3>Memory used</h3><p className="error">{err}</p></div>;
  if (!d) return <div className="card" id="memory"><h3>Memory used</h3><p className="muted">Loading…</p></div>;
  const rows = d.runs.filter((r) => !kind || r.label === kind);
  return (
    <div className="card" id="memory">
      <div className="card-head">
        <h3 style={{ margin: 0 }}>Memory used by refreshes and builds</h3>
        <span className="small ink-2">Noted every few seconds while each run goes, so a run that is stopped still shows what it used.</span>
      </div>
      {d.note && <p className="warn-note small" style={{ marginTop: 8 }}>The {d.note.label.toLowerCase()} of {when(d.note.started_at)} {d.note.words}.</p>}
      {!d.runs.length && (
        <p className="small muted">No run noted yet. The next refresh, build or update.bat rebuild is noted here (runs under 2 minutes
          that stay under 2 GB, like most hourly ones, are not kept). Switch off in <Link href="/settings#speed">Settings</Link>.</p>
      )}
      {run && (
        <div style={{ marginTop: 8 }}>
          <p style={{ margin: "4px 0" }}>
            <b>{run.label}</b>, {when(run.started_at)} · {STATE[run.state]}{run.state === "running" && run.stage_now ? `: ${run.stage_now}` : ""} · {took(run.seconds)}
          </p>
          <p className="small ink-2" style={{ margin: "4px 0" }}>
            Highest <b>{gb(run.peak)}</b>{run.pc_total ? ` of the PC's ${gb(run.pc_total)}` : ""}
            {run.peak_stage ? <>, during <b>{run.peak_stage}</b></> : null}
            {run.peak_db !== null ? `, DuckDB holding ${gb(run.peak_db)} of it` : ""}.
            {run.usual ? ` This kind of run usually reaches ${gb(run.usual)}.` : ""}
            {run.low_free !== null ? <> Lowest free on the PC <b style={run.short ? { color: "var(--warn-ink)" } : undefined}>{gb(run.low_free)}</b>
              {run.low_free_stage ? ` (during ${run.low_free_stage})` : ""}.</> : null}
            {run.commit_peak ? ` Memory asked of Windows at most ${gb(run.commit_peak)}.` : ""}
            {run.db_limit ? ` DuckDB's own limit was ${run.db_limit}${run.db_threads ? ` with ${run.db_threads} threads` : ""}.` : ""}
          </p>
          <TimeChart run={run} />
          <Stages run={run} />
          <Models run={run} />
          {!!run.others_when_low?.length && (
            <p className="small ink-2">When free memory ran low, the programs using most were: {run.others_when_low
              .map((o) => `${o.name}${o.count > 1 ? ` ×${o.count}` : ""} ${gb(o.bytes)}`).join(", ")}.</p>
          )}
        </div>
      )}
      {d.runs.length > 0 && (
        <>
          <div className="row" style={{ gap: 8, marginTop: 12, alignItems: "center" }}>
            <h4 style={{ margin: 0 }}>Every run noted</h4>
            <select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Kind of run">
              <option value="">Every kind</option>
              {kinds.map((k) => <option key={k} value={k}>{k}</option>)}
            </select>
          </div>
          <table className="small click-rows" style={{ marginTop: 6 }}>
            <thead><tr><th>Started</th><th>Kind</th><th>Took</th><th className="num">Highest</th><th>Used most in</th><th className="num">Lowest free</th><th /></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.file} className={run?.file === r.file ? "on" : ""} onClick={() => setPick(r.file)}>
                  <td>{when(r.started_at)}</td>
                  <td>{r.label}{r.state !== "finished" ? <span className="muted"> · {STATE[r.state]}</span> : null}</td>
                  <td>{took(r.seconds)}</td>
                  <td className="num">{gb(r.peak)}{r.peak_db !== null ? <span className="muted"> (DB {gb(r.peak_db)})</span> : null}</td>
                  <td>{r.peak_stage ?? ""}</td>
                  <td className="num">{gb(r.low_free)}</td>
                  <td>{r.over ? <span className="status warn">Over usual</span> : null}{r.over && r.short ? " " : null}{r.short ? <span className="status warn">PC short</span> : null}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="caption">
            A note shows only when a run goes over {d.rules.over_times}× its kind's usual highest (and {d.rules.over_gb} GB more), or leaves under{" "}
            {d.rules.low_free_gb} GB or {Math.round(d.rules.low_free_share * 100)}% of the PC's memory free. Kept 90 days in <code>{d.folder}</code>.
          </p>
        </>
      )}
    </div>
  );
}
