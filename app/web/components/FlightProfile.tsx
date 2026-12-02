"use client";

// A clicked plane's height and speed over this journey so far: two small line charts sharing a time axis
// (from the positions saved here, which carry the speed the plane reported, or else OpenSky's track).
import { useState } from "react";

type Row = [number, number | null, number | null];

function Line({ rows, i, colour, unit, label, toUnit }: { rows: Row[]; i: 1 | 2; colour: string; unit: string; label: string; toUnit: (v: number) => number }) {
  const [hover, setHover] = useState<number | null>(null);
  const pts = rows.map((r) => [r[0], r[i]] as [number, number | null]).filter((p): p is [number, number] => typeof p[1] === "number");
  if (pts.length < 3) return null;
  const w = 300, h = 54, t0 = rows[0][0], t1 = rows[rows.length - 1][0];
  const top = Math.max(1, ...pts.map((p) => p[1]));
  const x = (t: number) => (t1 > t0 ? ((t - t0) / (t1 - t0)) * w : 0), y = (v: number) => h - 2 - (v / top) * (h - 8);
  const d = pts.map((p, k) => `${k ? "L" : "M"}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join("");
  const last = pts[pts.length - 1];
  const shown = hover != null ? pts[hover] : last;
  const fmt = (v: number) => Math.round(toUnit(v)).toLocaleString();
  return (
    <div style={{ margin: "3px 0" }}>
      <div className="small" style={{ display: "flex", justifyContent: "space-between" }}>
        <b style={{ color: colour }}>{label}</b>
        <span className="muted">{fmt(shown[1])} {unit}{hover != null ? ` at ${new Date(shown[0] * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}` : " now"} · top {fmt(top)}</span>
      </div>
      <svg width="100%" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img" aria-label={`${label} over the journey`} style={{ display: "block", height: h }}
        onMouseLeave={() => setHover(null)}
        onMouseMove={(e) => {
          const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
          const t = t0 + ((e.clientX - r.left) / r.width) * (t1 - t0);
          let best = 0;
          pts.forEach((p, k) => { if (Math.abs(p[0] - t) < Math.abs(pts[best][0] - t)) best = k; });
          setHover(best);
        }}>
        <path d={`${d}L${x(last[0]).toFixed(1)},${h}L${x(pts[0][0]).toFixed(1)},${h}Z`} fill={colour} opacity={0.12} />
        <path d={d} fill="none" stroke={colour} strokeWidth={1.6} vectorEffect="non-scaling-stroke" />
        {hover != null && <line x1={x(pts[hover][0])} x2={x(pts[hover][0])} y1={0} y2={h} stroke="var(--ink-2)" strokeWidth={1} vectorEffect="non-scaling-stroke" />}
      </svg>
    </div>
  );
}

export default function FlightProfile({ rows, from }: { rows: Row[]; from?: string | null }) {
  if (!rows || rows.length < 3) return null;
  const t0 = rows[0][0], t1 = rows[rows.length - 1][0];
  const span = Math.round((t1 - t0) / 60);
  const clock = (t: number) => new Date(t * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  return (
    <div style={{ marginTop: 4 }}>
      <Line rows={rows} i={1} colour="var(--series-1)" unit="m" label="Height" toUnit={(v) => v} />
      <Line rows={rows} i={2} colour="var(--series-3)" unit="km/h" label="Speed over the ground" toUnit={(v) => v} />
      <p className="caption" style={{ margin: 0 }}>{clock(t0)} to {clock(t1)} ({Math.floor(span / 60)} h {span % 60} min), {from === "saved" ? "positions saved here" : "OpenSky's path (speed worked out from it)"}. Hover for a time.</p>
    </div>
  );
}
