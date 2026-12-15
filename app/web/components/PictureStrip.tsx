"use client";

// Then and now: every picture of the place on one time line, a row per kind (LINZ aerial photos, Esri's
// versions, Sentinel-2 by year, the newest Sentinel-2 pictures). Click a dot to show it as Before or After;
// the arrows step the After picture to the one before or after it in time.

import { useMemo, useState } from "react";
import type { Source } from "@/lib/thennow";

const ROWS: { kind: Source["kind"]; label: string; colour: string }[] = [
  { kind: "event", label: "Round the event", colour: "#c2255c" },
  { kind: "linz", label: "LINZ aerial", colour: "#2b8a3e" },
  { kind: "wayback", label: "Esri versions", colour: "#868e96" },
  { kind: "eox", label: "Sentinel-2 yearly", colour: "#1971c2" },
  { kind: "s2", label: "Newest Sentinel-2", colour: "#0b7285" },
];
const W = 1000, LEFT = 120, RIGHT = 14, ROW = 22, TOP = 8;

/** A picture's time as a decimal year (dates where known, else the middle of its year). */
export function whenOf(s: Source): number {
  const d = s.date;
  if (d && /^\d{4}-\d{2}-\d{2}/.test(d)) {
    const t = new Date(d.slice(0, 10) + "T00:00:00Z");
    return t.getUTCFullYear() + (t.getUTCMonth() * 30.4 + t.getUTCDate()) / 365.25;
  }
  return s.year + 0.5;
}

export default function PictureStrip({ list, pick, onPick }: { list: Source[]; pick: [string, string] | null; onPick: (i: 0 | 1, id: string) => void }) {
  const [side, setSide] = useState<0 | 1>(1);
  const now = new Date().getFullYear() + new Date().getMonth() / 12 + 0.05;
  const shown = useMemo(() => list.map((s) => ({ s, t: whenOf(s), kind: s.kind === "esri" ? "wayback" as const : s.kind })), [list]);
  const rows = ROWS.filter((r) => shown.some((x) => x.kind === r.kind));
  if (!shown.length) return null;
  const first = Math.floor(Math.min(...shown.map((x) => x.t)));
  // Recent years get most of the width: before 2010 is squeezed into the first third when the list goes back further.
  const split = first < 2005 ? 2010 : first;
  const x = (t: number) => {
    const w = W - LEFT - RIGHT;
    if (first >= split) return LEFT + ((t - first) / Math.max(1, now - first)) * w;
    return t < split ? LEFT + ((t - first) / (split - first)) * w * 0.33 : LEFT + w * 0.33 + ((t - split) / Math.max(1, now - split)) * w * 0.67;
  };
  const ticks: number[] = [];
  if (first < split) for (let y = Math.ceil(first / 10) * 10; y < split; y += 10) ticks.push(y);
  for (let y = split; y <= now; y += now - split > 12 ? 2 : 1) ticks.push(y);
  const h = TOP + rows.length * ROW + 22;
  const order = [...shown].sort((a, b) => a.t - b.t);
  const step = (dir: 1 | -1) => {
    const cur = order.findIndex((o) => o.s.id === pick?.[side]);
    const next = order[Math.max(0, Math.min(order.length - 1, (cur < 0 ? order.length : cur) + dir))];
    if (next) onPick(side, next.s.id);
  };
  return (
    <div className="picture-strip small" style={{ margin: "6px 0" }}>
      <div className="chips-row" style={{ margin: "0 0 2px" }}>
        <span className="muted">Every picture of this place. Click a dot to show it as</span>
        <span className="seg" role="group" aria-label="Clicking sets">
          <button className={side === 0 ? "on" : ""} aria-pressed={side === 0} onClick={() => setSide(0)}>Before</button>
          <button className={side === 1 ? "on" : ""} aria-pressed={side === 1} onClick={() => setSide(1)}>After</button>
        </span>
        <button onClick={() => step(-1)} title="The picture before this one in time">◀ Earlier</button>
        <button onClick={() => step(1)} title="The next picture in time">Later ▶</button>
      </div>
      <svg viewBox={`0 0 ${W} ${h}`} width="100%" role="img" aria-label="Pictures of this place over time" style={{ display: "block", maxHeight: 160 }}>
        {ticks.map((t) => (
          <g key={t}><line x1={x(t)} x2={x(t)} y1={TOP - 4} y2={h - 18} stroke="#e9ecef" />
            <text x={x(t)} y={h - 5} fontSize={11} textAnchor="middle" fill="#868e96">{t}</text></g>))}
        {first < split && <line x1={x(split)} x2={x(split)} y1={TOP - 4} y2={h - 18} stroke="#ced4da" strokeDasharray="3 3" />}
        {rows.map((r, i) => (
          <g key={r.kind}>
            <text x={LEFT - 8} y={TOP + i * ROW + ROW / 2 + 4} fontSize={12} textAnchor="end" fill="#495057">{r.label}</text>
            <line x1={LEFT} x2={W - RIGHT} y1={TOP + i * ROW + ROW / 2} y2={TOP + i * ROW + ROW / 2} stroke="#f1f3f5" />
            {shown.filter((o) => o.kind === r.kind).map((o) => {
              const isA = pick?.[0] === o.s.id, isB = pick?.[1] === o.s.id;
              const cx = x(o.t), cy = TOP + i * ROW + ROW / 2;
              return (
                <g key={o.s.id} style={{ cursor: "pointer" }} onClick={() => onPick(side, o.s.id)}>
                  <title>{`${o.s.label}${isA ? " (Before)" : isB ? " (After)" : ""}`}</title>
                  <circle cx={cx} cy={cy} r={10} fill="transparent" />
                  <circle cx={cx} cy={cy} r={isA || isB ? 7 : 5} fill={o.s.kind === "esri" ? "#fff" : r.colour} stroke={isA || isB ? "#000" : r.colour} strokeWidth={isA || isB ? 2.5 : 1.5} />
                  {(isA || isB) && <text x={cx} y={cy - 9} fontSize={10} textAnchor="middle" fontWeight={700}>{isA ? "B" : "A"}</text>}
                </g>);
            })}
          </g>))}
      </svg>
      <span className="muted">B = Before, A = After. The hollow grey dot is Esri&apos;s current picture, placed at the date it was taken.</span>
    </div>
  );
}
