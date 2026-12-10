"use client";

import { useCallback, useEffect, useState } from "react";
import type { EChartsOption } from "echarts";
import EChart from "@/components/EChart";
import { api, type BuildList, type BuildRow } from "@/lib/api";
import { chrome } from "@/lib/charts";
import { cssVar, seriesColor } from "@/lib/colors";

// Data page: the builds the pipeline keeps (warehouse/builds), how long each step took, and going
// back to an earlier one. A failed build never replaces the live one; this is for a build that
// passed its checks but looks wrong.
const OTHER = "everything else";
const when = (iso: string | null) => iso ? new Date(iso).toLocaleString("en-NZ", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }) : "";
const mins = (s: number | null) => (s === null ? "" : s < 90 ? `${Math.round(s)} s` : `${(s / 60).toFixed(1)} min`);

/** The few steps that take longest over all builds (the rest are summed as "everything else"). */
function mainSteps(runs: { steps: Record<string, number> | null }[], n = 5): string[] {
  const tot: Record<string, number> = {};
  for (const r of runs) for (const [k, v] of Object.entries(r.steps ?? {})) tot[k] = (tot[k] ?? 0) + v;
  return Object.entries(tot).sort((a, b) => b[1] - a[1]).slice(0, n).map(([k]) => k);
}

function split(steps: Record<string, number> | null, main: string[]): [string, number][] {
  if (!steps) return [];
  const out: [string, number][] = main.map((k) => [k, steps[k] ?? 0]);
  out.push([OTHER, Object.entries(steps).filter(([k]) => !main.includes(k)).reduce((a, [, v]) => a + v, 0)]);
  return out.filter(([, v]) => v > 0);
}

const colour = (main: string[], k: string) => (k === OTHER ? cssVar("--muted") : seriesColor(main.indexOf(k)));

export function BuildsCard() {
  const [d, setD] = useState<BuildList | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [ask, setAsk] = useState<BuildRow | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => api.builds().then(setD).catch((e) => setErr(String(e.message || e))), []);
  useEffect(() => { load(); }, [load]);
  if (err) return <div className="card"><h2>Builds</h2><p className="error">{err}</p></div>;
  if (!d || !d.builds.length) return null;
  const main = mainSteps(d.builds);
  const longest = Math.max(1, ...d.builds.map((b) => b.seconds ?? 0));
  const go = (b: BuildRow) => {
    setBusy(true);
    api.useBuild(b.build_id).then((x) => { setD(x); setAsk(null); }).catch((e) => setErr(String(e.message || e))).finally(() => setBusy(false));
  };
  const newest = d.builds.find((b) => b.build_id === d.newest);
  return (
    <div className="card" id="builds">
      <div className="card-head">
        <h2 style={{ margin: 0 }}>Builds</h2>
        <span className="small ink-2">The app reads the live build. A failed build never replaces it.</span>
      </div>
      {d.went_back && newest && (
        <p className="warn-note small" style={{ marginTop: 8 }}>
          You went back to an older build. The newest ({when(newest.made)}) is kept; the next refresh makes a new one.{" "}
          <button className="link small" disabled={busy} onClick={() => go(newest)}>Use the newest again</button>
        </p>
      )}
      <div className="builds">
        {d.builds.map((b) => {
          const parts = split(b.steps, main);
          return (
            <div className="build-row" key={b.file}>
              <div>
                <b>{when(b.made)}</b>
                <div className="small">
                  <span className={`status ${b.status === "live" ? "ok" : b.status === "failed" ? "warn" : ""}`}>
                    {b.status === "live" ? "Live" : b.status === "failed" ? "Failed" : "Kept"}</span>
                  {b.seconds !== null && <span className="ink-2"> {mins(b.seconds)}</span>}
                </div>
                <div className="small muted">
                  {b.status === "failed" ? "Stopped by a check; kept for a look." : b.steps ? "" : "Before step times were saved."}
                  {b.report && <> Report: <code title={b.report}>{b.build_id}.md</code></>}
                </div>
              </div>
              <div>
                {parts.length ? <>
                  <div className="steps-bar" style={{ width: `${Math.max(6, ((b.seconds ?? 0) / longest) * 100)}%` }}>
                    {parts.map(([k, v]) => <i key={k} title={`${k}: ${mins(v)}`}
                      style={{ width: `${(v / (b.seconds || 1)) * 100}%`, background: colour(main, k) }} />)}
                  </div>
                  <div className="small ink-2">{parts.map(([k, v]) => `${k} ${mins(v)}`).join(" · ")}</div>
                  {b.dbt_slowest.length > 0 && <div className="small muted">Slowest data models: {b.dbt_slowest.map(([n, t]) => `${n} ${mins(t)}`).join(", ")}</div>}
                </> : <span className="small muted">No step times</span>}
              </div>
              <div>
                {b.status === "live" ? <span className="small muted">In use</span>
                  : b.usable ? <button className="small" disabled={busy} onClick={() => setAsk(b)}>Go back to this</button>
                  : <span className="small muted" title={b.why_not ?? ""}>{b.status === "failed" ? "Can't be used" : "Too old to read"}</span>}
              </div>
            </div>
          );
        })}
      </div>
      {main.length > 0 && (
        <p className="caption">{[...main, OTHER].map((k) => (
          <span key={k} style={{ marginRight: 12, whiteSpace: "nowrap" }}><span className="swatch-inline" style={{ background: colour(main, k) }} /> {k}</span>))}</p>
      )}
      {ask && (
        <div className="confirm small">
          <b>Go back to the {when(ask.made)} build?</b>
          <p>The app switches to it straight away. Figures and forecasts added since then are hidden until the next refresh
            makes a new build. The newer builds are kept, so you can switch back.</p>
          <button className="primary small" disabled={busy} onClick={() => go(ask)}>Go back</button>{" "}
          <button className="small" onClick={() => setAsk(null)}>Cancel</button>
        </div>
      )}
    </div>
  );
}

/** Refresh history: build time by step, one bar per build that saved its step times. */
export function BuildTimesChart() {
  const [d, setD] = useState<BuildList | null>(null);
  useEffect(() => { api.builds().then(setD).catch(() => setD(null)); }, []);
  const runs = d?.history ?? [];
  const main = mainSteps(runs);
  const option = useCallback((): EChartsOption => {
    const base = chrome();
    const keys = [...main, OTHER];
    return {
      ...base,
      grid: { left: 8, right: 16, top: 34, bottom: 8, containLabel: true },
      legend: { top: 0, left: 0, icon: "roundRect", itemWidth: 12, itemHeight: 8, textStyle: { color: cssVar("--ink-2") } },
      tooltip: { ...(base.tooltip as object), trigger: "axis", confine: true,
        valueFormatter: (v: unknown) => `${Number(v).toFixed(1)} min` },
      xAxis: { type: "category", data: runs.map((r) => when(r.made)), axisLabel: { color: cssVar("--muted"), fontSize: 10, hideOverlap: true },
        axisLine: { lineStyle: { color: cssVar("--axis") } }, axisTick: { show: false } },
      yAxis: { type: "value", name: "min", nameTextStyle: { color: cssVar("--muted") },
        axisLabel: { color: cssVar("--muted") }, splitLine: { lineStyle: { color: cssVar("--grid") } } },
      series: keys.map((k) => ({
        type: "bar", name: k, stack: "t", barMaxWidth: 26, itemStyle: { color: colour(main, k) },
        data: runs.map((r) => Math.round((Object.fromEntries(split(r.steps, main))[k] ?? 0) / 6) / 10),
      })),
    };
  }, [runs, main]);
  if (!runs.length) return null;
  return (
    <div>
      <h3>Build time by step, minutes</h3>
      <EChart option={option} height={220} label="How long each build took, split by step" />
    </div>
  );
}
