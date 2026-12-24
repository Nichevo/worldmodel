"use client";

// Track record > Calibration: "when it said 30%, did it happen about 30% of the time?" for every forecaster
// that gives chances: the app's models (from their running record and their back-tests, with the correction
// learned from the back-test), the crowd sites, experts, you and the team calls.
import { useEffect, useState } from "react";
import type { EChartsOption } from "echarts";
import EChart from "@/components/EChart";
import { GradeChip } from "@/components/calls/CallCard";
import ScoreHelp, { TIPS } from "@/components/calls/ScoreHelp";
import { Guarded } from "@/components/Grid";
import { type CalBack, type CalBin, type CalRow, calls } from "@/lib/calls";
import { cssVar } from "@/lib/colors";

function option(sets: { name: string; bins: CalBin[]; color: string }[]): EChartsOption {
  const muted = cssVar("--muted");
  return {
    backgroundColor: "transparent", animation: false,
    grid: { left: 8, right: 12, top: sets.length > 1 ? 26 : 10, bottom: 8, containLabel: true },
    legend: sets.length > 1 ? { top: 0, textStyle: { color: muted } } : undefined,
    tooltip: { trigger: "item", formatter: (p) => {
      const d = (p as unknown as { data: [number, number, number] }).data;
      return `Said about ${d[0].toFixed(0)}% · happened ${d[1].toFixed(0)}% · ${d[2]} forecasts`;
    } },
    xAxis: { type: "value", min: 0, max: 100, name: "Said", nameLocation: "middle", nameGap: 22, axisLabel: { color: muted, formatter: "{value}%" },
      splitLine: { lineStyle: { color: cssVar("--grid") } } },
    yAxis: { type: "value", min: 0, max: 100, name: "Happened", axisLabel: { color: muted, formatter: "{value}%" },
      splitLine: { lineStyle: { color: cssVar("--grid") } } },
    series: [
      { type: "line", data: [[0, 0], [100, 100]], showSymbol: false, silent: true, lineStyle: { color: muted, type: "dashed", width: 1 } },
      ...sets.map((s) => ({
        type: "scatter" as const, name: s.name, itemStyle: { color: s.color },
        data: s.bins.map((b) => [100 * b.said, 100 * b.happened, b.n]),
        symbolSize: (d: number[]) => Math.max(6, Math.min(22, 4 + 3 * Math.sqrt(d[2]))),
      })),
    ],
  };
}

function verdict(bins: CalBin[]): string {
  const n = bins.reduce((a, b) => a + b.n, 0);
  if (!n) return "";
  const sure = bins.filter((b) => b.said >= 0.6 || b.said <= 0.4);
  const over = sure.reduce((a, b) => a + b.n * (Math.abs(b.said - 0.5) - Math.abs(b.happened - 0.5)), 0) / Math.max(1, sure.reduce((a, b) => a + b.n, 0));
  const gap = bins.reduce((a, b) => a + b.n * Math.abs(b.said - b.happened), 0) / n;
  if (gap < 0.05) return "Well calibrated: what it says happens about as often as it says.";
  if (over > 0.05) return "Too sure: its firm calls come true less often than it says.";
  if (over < -0.05) return "Not sure enough: its firm calls come true more often than it says.";
  return "A little off in places (see the dots away from the line).";
}

function RecordCard({ r }: { r: CalRow }) {
  return (
    <div className="card">
      <h4 style={{ margin: 0 }}>{r.who}</h4>
      <p className="small muted" style={{ margin: "2px 0" }}>{r.n.toLocaleString()} checked chances · {r.events} happened · Brier {r.brier.toFixed(3)}
        {r.grade && <> · <GradeChip g={r.grade} c={{ kind: "chance", usual_label: "", src: r.who_kind === "app" ? "model" : r.who_kind === "team" ? "team" : "crowd" }} /></>}</p>
      <EChart option={() => option([{ name: r.who, bins: r.bins, color: cssVar("--series-1") }])} height={200} label={`${r.who}: said against happened`} />
      <p className="small">{verdict(r.bins)}</p>
    </div>
  );
}

function BackCard({ b }: { b: CalBack }) {
  const sets = [{ name: "Raw", bins: b.bins_newer_raw ?? b.bins_raw, color: cssVar("--div-neg-3") }];
  if (b.bins_newer_corrected) sets.push({ name: "Corrected", bins: b.bins_newer_corrected, color: cssVar("--div-pos-3") });
  return (
    <div className="card">
      <h4 style={{ margin: 0 }}>{b.label}</h4>
      <p className="small muted" style={{ margin: "2px 0" }}>{b.n.toLocaleString()} back-test chances{b.cut ? `; correction learned before ${b.cut}, checked from then on` : ""}</p>
      <EChart option={() => option(sets)} height={200} label={`${b.label}: said against happened, raw and corrected`} />
      <p className="small">{verdict(b.bins_newer_raw ?? b.bins_raw)} <span className={b.use ? "tone good" : "muted"}>{b.why}</span></p>
    </div>
  );
}

export default function Calibration() {
  const [d, setD] = useState<{ record: CalRow[]; backtest: CalBack[] } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { calls.calibration().then(setD).catch((e) => setErr(String(e.message || e))); }, []);
  if (err) return <p className="error">{err}</p>;
  if (!d) return <p className="muted">Loading…</p>;
  return (
    <Guarded>
      <p className="ink-2" style={{ marginTop: 0, maxWidth: 860 }}>{TIPS.calibration} Dot size: how many forecasts. A forecaster can be right
        more often than not and still be badly calibrated, and a well calibrated one is one whose chances you can take at face value.</p>
      <h3>From the record: forecasts made at the time</h3>
      {d.record.length ? <div className="cal-grid">{d.record.map((r) => <RecordCard key={r.group} r={r} />)}</div>
        : <p className="muted">No forecaster has 10 checked chances yet. Crowd sites' resolved questions and the app's chance models fill this in as questions close.</p>}
      <h3>From the back-tests: the app's chance models, and the correction learned</h3>
      <p className="small ink-2" style={{ marginTop: 0 }}>{TIPS.corrected}</p>
      {d.backtest.length ? <div className="cal-grid">{d.backtest.map((b) => <BackCard key={b.family} b={b} />)}</div>
        : <p className="muted">The back-tests are worked out in the background after each refresh; they show here once ready.</p>}
      <ScoreHelp only={["Calibration", "Brier score (chances)", "Brier skill", "Corrected chances"]} />
    </Guarded>
  );
}
