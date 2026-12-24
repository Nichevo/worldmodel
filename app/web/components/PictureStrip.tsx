"use client";

// Then and now: every picture of the place on one time line, a row per kind (Maxar, LINZ and national aerial photos, Esri's
// versions, Sentinel-2 by year, the newest Sentinel-2 pictures), each dot coloured by how much detail the
// picture has. Click a dot to show it as Before or After; the arrows step through them in time. The last
// few years get most of the width, since most pictures are recent.

import { useEffect, useMemo, useRef, useState } from "react";
import type { Source } from "@/lib/thennow";

const ROWS: { kind: Source["kind"]; label: string }[] = [
  { kind: "event", label: "Round the event" }, { kind: "maxar", label: "Maxar/Vantor/ICEYE" }, { kind: "linz", label: "LINZ aerial" },
  { kind: "aerial", label: "National aerial" }, { kind: "wayback", label: "Esri" },
  { kind: "eox", label: "Sentinel-2 yearly" }, { kind: "s2", label: "Sentinel-2 newest" },
];
// Detail (metres per pixel), sharpest first: dark to light, so a sharp picture stands out.
export const DETAIL: { most: number; label: string; colour: string }[] = [
  { most: 0.1, label: "10 cm or sharper", colour: "#3b0f70" },
  { most: 0.3, label: "to 30 cm", colour: "#5f3dc4" },
  { most: 0.6, label: "to 60 cm", colour: "#1c7ed6" },
  { most: 2, label: "to 2 m", colour: "#0ca678" },
  { most: 9.9, label: "to 10 m", colour: "#94d82d" },
  { most: Infinity, label: "10 m", colour: "#fab005" },
];
const detailColour = (m: number | null | undefined) => (m == null ? "#ced4da" : DETAIL.find((d) => m <= d.most)!.colour);
const LEFT = 118, RIGHT = 10, ROW = 20, TOP = 8;

/** A picture's time as a decimal year (dates where known, else the middle of its year). */
export function whenOf(s: Source): number {
  const d = s.date;
  if (d && /^\d{4}-\d{2}-\d{2}/.test(d)) {
    const t = new Date(d.slice(0, 10) + "T00:00:00Z");
    return t.getUTCFullYear() + (t.getUTCMonth() * 30.4 + t.getUTCDate()) / 365.25;
  }
  return s.year + 0.5;
}

/** A scale in pieces: [time, share of the width] stops, so old decades are squeezed and recent years spread. */
function scaleFor(first: number, now: number, W: number): (t: number) => number {
  // the last year gets 30% of the width, the two before it 30%, back to 2010 a quarter, anything older the rest
  const stops: [number, number][] = first < 2005 ? [[first, 0], [2010, 0.14], [now - 3, 0.4], [now - 1, 0.7], [now, 1]]
    : first < now - 4 ? [[first, 0], [now - 3, 0.3], [now - 1, 0.65], [now, 1]] : [[first, 0], [now - 1, 0.5], [now, 1]];
  const w = W - LEFT - RIGHT;
  return (t: number) => {
    for (let i = 1; i < stops.length; i++) {
      const [t0, f0] = stops[i - 1], [t1, f1] = stops[i];
      if (t <= t1 || i === stops.length - 1) return LEFT + (f0 + ((Math.max(t0, t) - t0) / Math.max(0.01, t1 - t0)) * (f1 - f0)) * w;
    }
    return LEFT + w;
  };
}

export default function PictureStrip({ list, pick, onPick }: { list: Source[]; pick: [string, string] | null; onPick: (i: 0 | 1, id: string) => void }) {
  const [side, setSide] = useState<0 | 1>(1);
  const box = useRef<HTMLDivElement>(null);
  const [W, setW] = useState(1000); // drawn at the strip's own width, so dots stay round and labels the same size
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setW(Math.max(400, Math.round(el.clientWidth))));
    ro.observe(el);
    return () => ro.disconnect();
  }, [list.length > 0]); // eslint-disable-line react-hooks/exhaustive-deps
  const shown = useMemo(() => list.map((s) => ({ s, t: whenOf(s), kind: s.kind === "esri" ? "wayback" as const : s.kind })), [list]);
  if (!shown.length) return <div ref={box} />;
  const nowD = new Date();
  const now = nowD.getUTCFullYear() + nowD.getUTCMonth() / 12 + 0.08;
  const rows = ROWS.filter((r) => shown.some((x) => x.kind === r.kind));
  const first = Math.floor(Math.min(...shown.map((x) => x.t)));
  const x = scaleFor(first, now, W);
  const ticks: number[] = [];
  const decade = (x(2010) - x(first)) / Math.max(1, (2010 - first) / 10) < 40 ? 20 : 10; // older decades: every 20 years when tight
  if (first < 2005) for (let y = Math.ceil(first / decade) * decade; y < 2010; y += decade) ticks.push(y);
  for (let y = first < 2005 ? 2010 : first; y <= now; y += y < now - 3 ? 2 : 1) ticks.push(y);
  const h = TOP + rows.length * ROW + 18;
  const order = [...shown].sort((a, b) => a.t - b.t);
  const step = (dir: 1 | -1) => {
    const cur = order.findIndex((o) => o.s.id === pick?.[side]);
    const next = order[Math.max(0, Math.min(order.length - 1, (cur < 0 ? order.length : cur) + dir))];
    if (next) onPick(side, next.s.id);
  };
  const used = DETAIL.filter((d, i) => shown.some((o) => o.s.metres != null && o.s.metres <= d.most && (i === 0 || o.s.metres > DETAIL[i - 1].most)));
  return (
    <div className="picture-strip small" style={{ display: "flex", gap: 8, alignItems: "flex-start", margin: "2px 0 4px" }}>
      <div style={{ display: "flex", flexDirection: "column", gap: 3, flex: "0 0 auto" }}>
        <span className="seg" role="group" aria-label="A click on a dot sets" title="A click on a dot sets this picture">
          <button className={side === 0 ? "on" : ""} aria-pressed={side === 0} onClick={() => setSide(0)}>Before</button>
          <button className={side === 1 ? "on" : ""} aria-pressed={side === 1} onClick={() => setSide(1)}>After</button>
        </span>
        <span style={{ display: "flex", gap: 3 }}>
          <button onClick={() => step(-1)} title="The picture before this one in time" style={{ flex: 1 }}>◀</button>
          <button onClick={() => step(1)} title="The next picture in time" style={{ flex: 1 }}>▶</button>
        </span>
      </div>
      <div ref={box} style={{ flex: 1, minWidth: 0 }}>
        <svg viewBox={`0 0 ${W} ${h}`} width={W} height={h} role="img" aria-label="Pictures of this place over time" style={{ display: "block", maxWidth: "100%" }}>
          {ticks.map((t) => (
            <g key={t}><line x1={x(t)} x2={x(t)} y1={TOP - 3} y2={h - 14} stroke="var(--grid)" />
              <text x={x(t)} y={h - 3} fontSize={12} textAnchor="middle" fill="var(--muted)">{t}</text></g>))}
          {rows.map((r, i) => (
            <g key={r.kind}>
              <text x={LEFT - 6} y={TOP + i * ROW + ROW / 2 + 4} fontSize={13} textAnchor="end" fill="var(--ink-2)">{r.label}</text>
              <line x1={LEFT} x2={W - RIGHT} y1={TOP + i * ROW + ROW / 2} y2={TOP + i * ROW + ROW / 2} stroke="var(--grid)" />
              {shown.filter((o) => o.kind === r.kind).map((o) => {
                const isA = pick?.[0] === o.s.id, isB = pick?.[1] === o.s.id;
                const cx = x(o.t), cy = TOP + i * ROW + ROW / 2;
                const tip = `${o.s.label}${o.s.metres != null ? "" : " (detail not known)"}${isA ? " (Before)" : isB ? " (After)" : ""}`;
                return (
                  <g key={o.s.id} style={{ cursor: "pointer" }} onClick={() => onPick(side, o.s.id)}>
                    <title>{tip}</title>
                    <circle cx={cx} cy={cy} r={8} fill="transparent" />
                    <circle cx={cx} cy={cy} r={isA || isB ? 7 : 5.5} fill={detailColour(o.s.metres)} fillOpacity={0.9}
                      stroke={isA || isB ? "#000" : o.s.kind === "esri" ? "#000" : "#fff"} strokeWidth={isA || isB ? 2 : o.s.kind === "esri" ? 1.2 : 0.8}
                      strokeDasharray={o.s.kind === "esri" && !isA && !isB ? "2 1.5" : undefined} />
                    {(isA || isB) && <text x={cx} y={cy - 7.5} fontSize={9} textAnchor="middle" fontWeight={700} fill="var(--ink)">{isA ? "B" : "A"}</text>}
                  </g>);
              })}
            </g>))}
        </svg>
        <div className="muted" style={{ display: "flex", flexWrap: "wrap", gap: "2px 10px", fontSize: "0.75rem" }}>
          <span>Detail:</span>
          {used.map((d) => <span key={d.label}><span style={{ display: "inline-block", width: 9, height: 9, borderRadius: 5, background: d.colour, marginRight: 3 }} />{d.label}</span>)}
          {shown.some((o) => o.s.metres == null) && <span><span style={{ display: "inline-block", width: 9, height: 9, borderRadius: 5, background: "#ced4da", marginRight: 3 }} />not known</span>}
          <span>· B Before, A After · dashed: Esri&apos;s current picture</span>
        </div>
      </div>
    </div>
  );
}
