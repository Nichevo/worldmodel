"use client";

// A lens over a bubble chart: a circle the reader drags over a crowded spot. The
// countries nearest its middle are listed beside it, each with a thin line to its dot
// and its values, plus "+N more". Click an empty part of the chart to move it there,
// turn the mouse wheel over it (or press + and -) to resize it, and arrow keys move it.
// `findId` moves it onto a country (the panel's Find box). Drawn as an SVG over the
// ECharts chart, using the chart's own sums for where each dot is.
import type { ECharts } from "echarts";
import { useEffect, useMemo, useRef, useState } from "react";

export type LensItem = { id: string; name: string; x: number; y: number; text: string };
type Placed = LensItem & { px: number; py: number };

const MIN_R = 24, MAX_R = 160, ROW = 36, BOX_W = 196, MAX_ROWS = 5;

export default function ScatterLens({ chart, items, findId, version }: {
  chart: ECharts | null; items: LensItem[]; findId: string | null; version: string;
}) {
  const [placed, setPlaced] = useState<Placed[]>([]);
  const [box, setBox] = useState({ w: 0, h: 0 });
  // The lens middle as a share of the chart's width and height, so it stays put when the panel resizes.
  const [at, setAt] = useState<{ fx: number; fy: number } | null>(null);
  const [r, setR] = useState(56);
  const drag = useRef<{ dx: number; dy: number } | null>(null);
  const circle = useRef<SVGCircleElement>(null);
  const itemsRef = useRef(items);
  itemsRef.current = items;

  // Where every dot is on screen, worked out again whenever the chart finishes drawing.
  useEffect(() => {
    if (!chart) return;
    const measure = () => {
      if (chart.isDisposed()) return;
      const w = chart.getWidth(), h = chart.getHeight();
      setBox({ w, h });
      const out: Placed[] = [];
      for (const it of itemsRef.current) {
        const p = chart.convertToPixel({ gridIndex: 0 }, [it.x, it.y]) as number[] | undefined;
        if (p && Number.isFinite(p[0]) && Number.isFinite(p[1])) out.push({ ...it, px: p[0], py: p[1] });
      }
      setPlaced(out);
    };
    measure();
    chart.on("finished", measure);
    return () => { if (!chart.isDisposed()) chart.off("finished", measure); };
  }, [chart, version]);

  // First time round: start on the most crowded spot.
  useEffect(() => {
    if (at || !placed.length || !box.w) return;
    let best = placed[0], most = -1;
    for (const p of placed) {
      const n = placed.filter((q) => Math.hypot(q.px - p.px, q.py - p.py) <= r).length;
      if (n > most) { most = n; best = p; }
    }
    setAt({ fx: best.px / box.w, fy: best.py / box.h });
  }, [placed, box, at, r]);

  // The Find box: jump onto that country.
  useEffect(() => {
    if (!findId || !box.w) return;
    const p = placed.find((q) => q.id === findId);
    if (p) setAt({ fx: p.px / box.w, fy: p.py / box.h });
  }, [findId]); // eslint-disable-line react-hooks/exhaustive-deps

  // A click on an empty part of the plot moves the lens there.
  useEffect(() => {
    if (!chart) return;
    const zr = chart.getZr();
    const click = (e: { target?: unknown; offsetX: number; offsetY: number }) => {
      if (e.target || !chart.containPixel({ gridIndex: 0 }, [e.offsetX, e.offsetY])) return;
      setAt({ fx: e.offsetX / chart.getWidth(), fy: e.offsetY / chart.getHeight() });
    };
    zr.on("click", click);
    return () => { if (!chart.isDisposed()) zr.off("click", click); };
  }, [chart]);

  // The mouse wheel over the lens resizes it (a native listener, so the page does not scroll).
  useEffect(() => {
    const el = circle.current;
    if (!el) return;
    const wheel = (e: WheelEvent) => { e.preventDefault(); setR((v) => Math.min(MAX_R, Math.max(MIN_R, v - Math.sign(e.deltaY) * 6))); };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  });

  const cx = at ? at.fx * box.w : 0, cy = at ? at.fy * box.h : 0;
  const inside = useMemo(() => placed.filter((p) => Math.hypot(p.px - cx, p.py - cy) <= r)
    .sort((a, b) => Math.hypot(a.px - cx, a.py - cy) - Math.hypot(b.px - cx, b.py - cy)), [placed, cx, cy, r]);
  if (!chart || !at || !box.w) return null;

  const shown = inside.slice(0, MAX_ROWS);
  const more = inside.length - shown.length;
  const right = cx + r + 30 + BOX_W < box.w;
  const bx = right ? cx + r + 26 : Math.max(2, cx - r - 26 - BOX_W);
  const bh = shown.length * ROW + 8;
  const by = Math.max(2, Math.min(box.h - bh - 2, cy - bh / 2));

  const local = (e: React.PointerEvent) => {
    const b = ((e.currentTarget as SVGGraphicsElement).ownerSVGElement ?? e.currentTarget).getBoundingClientRect();
    return [e.clientX - b.left, e.clientY - b.top] as const;
  };
  const moveTo = (x: number, y: number) => setAt({ fx: Math.min(1, Math.max(0, x / box.w)), fy: Math.min(1, Math.max(0, y / box.h)) });
  const key = (e: React.KeyboardEvent) => {
    const step = e.shiftKey ? 40 : 10;
    const moves: Record<string, [number, number]> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    if (moves[e.key]) { e.preventDefault(); moveTo(cx + moves[e.key][0], cy + moves[e.key][1]); }
    else if (e.key === "+" || e.key === "=") { e.preventDefault(); setR((v) => Math.min(MAX_R, v + 6)); }
    else if (e.key === "-") { e.preventDefault(); setR((v) => Math.max(MIN_R, v - 6)); }
  };

  return (
    <svg className="scatter-lens" width={box.w} height={box.h} aria-hidden={false}>
      <circle ref={circle} cx={cx} cy={cy} r={r} className="scatter-lens-ring" tabIndex={0} role="button"
        aria-label={`Lens: ${inside.length} countries inside${shown.length ? `, nearest ${shown.map((p) => p.name).join(", ")}` : ""}. Drag or use the arrow keys to move it, + and - to resize it`}
        onPointerDown={(e) => {
          const [x, y] = local(e);
          drag.current = { dx: x - cx, dy: y - cy };
          e.currentTarget.setPointerCapture(e.pointerId);
        }}
        onPointerMove={(e) => { if (drag.current) { const [x, y] = local(e); moveTo(x - drag.current.dx, y - drag.current.dy); } }}
        onPointerUp={(e) => { drag.current = null; e.currentTarget.releasePointerCapture(e.pointerId); }}
        onKeyDown={key} />
      {shown.map((p, i) => (
        <line key={p.id} x1={p.px} y1={p.py} x2={right ? bx : bx + BOX_W} y2={by + 10 + i * ROW + 8} className="scatter-lens-leader" />
      ))}
      {shown.length > 0 && <rect x={bx} y={by} width={BOX_W} height={bh} rx={4} className="scatter-lens-box" />}
      {shown.map((p, i) => (
        <g key={p.id}>
          <text x={bx + 9} y={by + 10 + i * ROW + 10} className="scatter-lens-name">{p.name.length > 24 ? `${p.name.slice(0, 23)}…` : p.name}</text>
          <text x={bx + 9} y={by + 10 + i * ROW + 25} className="scatter-lens-value">{p.text}</text>
        </g>
      ))}
      {more > 0 && <text x={cx} y={Math.min(box.h - 4, cy + r + 15)} textAnchor="middle" className="scatter-lens-more">+{more} more</text>}
    </svg>
  );
}
