"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { yl } from "@/lib/long";
import { setMapYear } from "@/lib/longYear";
import { saveSettings, useSettings } from "@/lib/settings";

const MIN = -3400, MAX = 2024;
const clamp = (y: number) => Math.max(MIN, Math.min(MAX, Math.round(y))) || 1;
const ZOOMS: { id: string; label: string; span: number | null }[] = [
  { id: "all", label: "All 5,400 years", span: null }, { id: "1000", label: "1,000 years", span: 1000 }, { id: "200", label: "200 years", span: 200 },
];
const ERA_TINTS = ["#d9c7a8", "#c4cfdb", "#d4c4da", "#c9dcc4", "#e2cfb3", "#c6d6e4", "#dccbc0", "#cfd8c0", "#d8c9d9"];

export type Era = { from: number; to: number; name: string };

// The year bar under a map in history mode: era bands (click one to go there), a strip of how
// much happened in view, the year with steps, Play, time zoom and events either side, quick
// jumps to each era, and Back to now.
export default function HistoryBar({ year, eras, eventYears, onNow }: {
  year: number; eras: Era[]; eventYears: number[]; onNow: () => void;
}) {
  const s = useSettings();
  const win = s.history_map_window ?? 25;
  const [step, setStep] = useState(10);
  const [zoom, setZoom] = useState("all");
  const [playing, setPlaying] = useState(false);
  const [text, setText] = useState(String(year));
  useEffect(() => setText(String(year)), [year]);
  const yr = useRef(year);
  yr.current = year;
  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => {
      const next = clamp(yr.current + step);
      setMapYear(next);
      if (next >= MAX) setPlaying(false);
    }, step >= 50 ? 900 : 700);
    return () => clearInterval(t);
  }, [playing, step]);
  const span = ZOOMS.find((z) => z.id === zoom)?.span ?? null;
  const [a, b] = useMemo(() => {
    if (!span) return [MIN, MAX];
    let lo = year - span / 2, hi = year + span / 2;
    if (lo < MIN) { hi += MIN - lo; lo = MIN; }
    if (hi > MAX) { lo -= hi - MAX; hi = MAX; }
    return [Math.round(lo), Math.round(hi)];
  }, [span, year]);
  const X = (y: number) => ((y - a) / (b - a)) * 1000;
  const buckets = useMemo(() => {
    const n = 100, c = new Array(n).fill(0);
    for (const y of eventYears) if (y >= a && y <= b) c[Math.min(n - 1, Math.floor(((y - a) / (b - a)) * n))]++;
    return c as number[];
  }, [eventYears, a, b]);
  const most = Math.max(1, ...buckets);
  const svg = useRef<SVGSVGElement>(null);
  const pick = (e: React.MouseEvent) => {
    const r = svg.current?.getBoundingClientRect();
    if (r) setMapYear(clamp(a + ((e.clientX - r.left) / r.width) * (b - a)));
  };
  return (
    <div className="hist-bar">
      <svg ref={svg} className="hist-strip" viewBox="0 0 1000 46" preserveAspectRatio="none" onClick={pick}
        role="img" aria-label="Eras and how much happened in view; click to go to that year">
        {eras.filter((e) => e.to > a && e.from < b).map((e, i) => {
          const x1 = Math.max(0, X(e.from)), x2 = Math.min(1000, X(e.to));
          return (
            <g key={e.from}>
              <rect x={x1} y={0} width={Math.max(0, x2 - x1)} height={16} fill={ERA_TINTS[eras.indexOf(e) % ERA_TINTS.length]}
                onClick={(ev) => { ev.stopPropagation(); setMapYear(clamp(Math.max(e.from, a))); }}>
                <title>{`${e.name}: ${yl(e.from)} to ${yl(Math.min(e.to, MAX))}. Click to go there.`}</title>
              </rect>
              {x2 - x1 > 60 && i >= 0 && <text x={x1 + 4} y={12} className="hist-era-text">{e.name}</text>}
            </g>
          );
        })}
        <rect x={X(year - win)} y={17} width={Math.max(1, X(year + win) - X(year - win))} height={29} className="hist-window" />
        {buckets.map((c, i) => c ? <rect key={i} x={i * 10 + 1} y={46 - (c / most) * 26} width={8} height={(c / most) * 26} className="hist-count" /> : null)}
        <line x1={X(year)} x2={X(year)} y1={0} y2={46} className="hist-now" />
      </svg>
      <input type="range" min={a} max={b} value={year} onChange={(e) => setMapYear(+e.target.value)} aria-label="Year shown" className="hist-range" />
      <div className="hist-row">
        <b className="hist-year">{yl(year)}</b>
        <button className="small" title={`Back ${step} years`} onClick={() => setMapYear(clamp(year - step))}>◀</button>
        <button className="small" onClick={() => setPlaying(!playing)} aria-pressed={playing}>{playing ? "❚❚ Stop" : "▶ Play"}</button>
        <button className="small" title={`On ${step} years`} onClick={() => setMapYear(clamp(year + step))}>▶</button>
        <label className="small">Step <select value={step} onChange={(e) => setStep(+e.target.value)}>
          {[1, 10, 50, 100].map((n) => <option key={n} value={n}>{n === 1 ? "1 year" : `${n} years`}</option>)}
        </select></label>
        <label className="small">Time zoom <select value={zoom} onChange={(e) => setZoom(e.target.value)}>
          {ZOOMS.map((z) => <option key={z.id} value={z.id}>{z.label}</option>)}
        </select></label>
        <label className="small">Events <select value={win} onChange={(e) => saveSettings({ history_map_window: +e.target.value }).catch(() => {})}>
          {[10, 25, 50, 100].map((w) => <option key={w} value={w}>± {w} years</option>)}
        </select></label>
        <label className="small">Year <input type="number" value={text} min={MIN} max={MAX} style={{ width: 76 }}
          onChange={(e) => setText(e.target.value)} onBlur={() => Number.isFinite(+text) && setMapYear(clamp(+text))}
          onKeyDown={(e) => { if (e.key === "Enter" && Number.isFinite(+text)) setMapYear(clamp(+text)); }} /></label>
        <span className="spacer" />
        <button className="small" onClick={onNow} title="Back to today's map: your background figure and layers come back">Back to now</button>
      </div>
      <div className="hist-jumps small">
        <span className="muted">Jump to</span>
        {eras.map((e) => <button key={e.from} className="link small" onClick={() => setMapYear(clamp(Math.max(e.from, MIN)))} title={e.name}>{yl(Math.max(e.from, MIN))}</button>)}
        <span className="muted">Negative years are BC. Bars: how many well-known events happened in view.</span>
      </div>
    </div>
  );
}
