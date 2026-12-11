"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import ChartCard from "@/components/ChartCard";
import { api, type Indicator, type SeriesRow } from "@/lib/api";
import { useChartEvents } from "@/lib/events";
import { formatValue } from "@/lib/format";
import { periodWords, px } from "@/lib/period";
import { useSettings } from "@/lib/settings";
import { KEY_COUNTRIES } from "@/lib/topics";

// History pop-up: click any figure on the Economy pages (World grid cell, Economy now row,
// Markets and Currencies rows) to see its whole history in a pop-up chart, with ranges, the key
// countries beside it, events, the high, low and average, its source and when it is next out.
// Any page opens it with openHistory({...}); HistoryHost (mounted once in the layout) shows it.
// Hovering a cell shows its recent line first (Settings › Economy: preview on hover).

export type HistoryAsk = {
  indicator: string; entity: string; name: string; label?: string; unit?: string; decimals?: number | null;
  source?: string; next?: { date: string; title: string; estimated: boolean } | null; note?: string;
};

const EVENT = "wm-history";

export function openHistory(ask: HistoryAsk) {
  if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent<HistoryAsk>(EVENT, { detail: ask }));
}

let indicatorCache: Promise<Map<string, Indicator>> | null = null;
export function indicatorsById(): Promise<Map<string, Indicator>> {
  if (!indicatorCache) {
    indicatorCache = api.indicators().then((xs) => new Map(xs.map((i) => [i.indicator_id, i])))
      .catch((e) => { indicatorCache = null; throw e; });
  }
  return indicatorCache;
}

const RANGES: [string, number | null][] = [["1Y", 1], ["2Y", 2], ["5Y", 5], ["10Y", 10], ["All", null]];

function Popup({ ask, onClose }: { ask: HistoryAsk; onClose: () => void }) {
  const [ind, setInd] = useState<Indicator | null | undefined>(undefined);
  const [range, setRange] = useState<number | null>(10);
  const [others, setOthers] = useState<string[]>([]);
  const [events, setEvents] = useState(true);
  const [rows, setRows] = useState<SeriesRow[] | null>(null);
  useEffect(() => {
    let live = true;
    indicatorsById().then((m) => live && setInd(m.get(ask.indicator) ?? null)).catch(() => live && setInd(null));
    return () => { live = false; };
  }, [ask.indicator]);
  const thisYear = new Date().getFullYear();
  const start = range == null ? undefined : thisYear - range;
  useEffect(() => {
    let live = true;
    setRows(null);
    api.series(ask.indicator, [ask.entity], start).then((r) => live && setRows(r)).catch(() => live && setRows([]));
    return () => { live = false; };
  }, [ask.indicator, ask.entity, start]);
  const entities = useMemo(() => [{ id: ask.entity, name: ask.name },
    ...KEY_COUNTRIES.filter((k) => others.includes(k.id) && k.id !== ask.entity)], [ask.entity, ask.name, others]);
  const evRows = useChartEvents(events ? [ask.entity] : []);
  const unit = ask.unit ?? ind?.unit ?? "";
  const dec = ask.decimals ?? 1;
  const stats = useMemo(() => {
    const pts = (rows ?? []).filter((r) => r.entity_id === ask.entity && r.value != null).sort((a, b) => px(a.period) - px(b.period));
    if (!pts.length) return null;
    let hi = pts[0], lo = pts[0], sum = 0;
    for (const p of pts) { if (p.value > hi.value) hi = p; if (p.value < lo.value) lo = p; sum += p.value; }
    return { hi, lo, avg: sum / pts.length, first: pts[0], last: pts[pts.length - 1], n: pts.length };
  }, [rows, ask.entity]);
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  const f = (v: number) => formatValue(v, unit, dec);
  const title = ask.label ?? ind?.name ?? ask.indicator;
  return (
    <div className="find-big-back" onClick={onClose}>
      <div className="find-big card" role="dialog" aria-modal="true" aria-label={`${title}, ${ask.name}`} style={{ maxWidth: 900 }} onClick={(e) => e.stopPropagation()}>
        <div className="row">
          <h2 style={{ margin: 0 }}>{title} <span className="muted" style={{ fontWeight: 400 }}>· {ask.name}</span></h2>
          <span className="spacer" />
          <button className="close-x" onClick={onClose} aria-label="Close" title="Close (Esc)">×</button>
        </div>
        <div className="chips-row" style={{ marginTop: 6 }}>
          <span className="seg small" role="group" aria-label="Range">
            {RANGES.map(([l, y]) => <button key={l} className={range === y ? "on" : ""} onClick={() => setRange(y)}>{l}</button>)}
          </span>
          <span className="small muted" style={{ marginLeft: 8 }}>Add:</span>
          {KEY_COUNTRIES.filter((k) => k.id !== ask.entity).map((k) => (
            <button key={k.id} className={`chip${others.includes(k.id) ? " on" : ""}`}
              onClick={() => setOthers(others.includes(k.id) ? others.filter((x) => x !== k.id) : [...others, k.id])}>{k.name}</button>
          ))}
          <label className="small" style={{ marginLeft: 8 }}><input type="checkbox" checked={events} onChange={(e) => setEvents(e.target.checked)} /> Events</label>
        </div>
        {stats && (
          <p className="small" style={{ margin: "6px 0" }}>
            Latest <b>{f(stats.last.value)}</b> ({periodWords(stats.last.period)}). Over {range == null ? "the whole record" : `${range} year${range > 1 ? "s" : ""}`}:
            {" "}high <b>{f(stats.hi.value)}</b> ({periodWords(stats.hi.period)}), low <b>{f(stats.lo.value)}</b> ({periodWords(stats.lo.period)}),
            {" "}average <b>{f(stats.avg)}</b>. Record starts {periodWords(stats.first.period)}.
          </p>
        )}
        {ind === undefined && <p className="muted">Loading…</p>}
        {ind === null && <p className="small muted">This figure&apos;s indicator is switched off or not in the catalogue, so it can&apos;t be charted here.</p>}
        {ind && <ChartCard key={`${ask.indicator}-${start}`} indicator={ind} entities={entities} start={start} height={340} events={evRows} />}
        <p className="caption">
          {ask.source && <>Source: {ask.source}. </>}
          {ask.next && <>Next out {new Date(`${ask.next.date}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}
            {ask.next.estimated ? " (estimated date)" : ""}: {ask.next.title}. </>}
          {ask.note && <>{ask.note} </>}
          <Link href={`/indicator/${ask.indicator}?entities=${[ask.entity, ...others].join(",")}`} onClick={onClose}>Open full chart</Link>
          {" · "}<Link href={`/entity/${ask.entity}#economy-now`} onClick={onClose}>{ask.name} page</Link>
        </p>
      </div>
    </div>
  );
}

export default function HistoryHost() {
  const [ask, setAsk] = useState<HistoryAsk | null>(null);
  useEffect(() => {
    const on = (e: Event) => setAsk((e as CustomEvent<HistoryAsk>).detail);
    window.addEventListener(EVENT, on);
    return () => window.removeEventListener(EVENT, on);
  }, []);
  const close = useCallback(() => setAsk(null), []);
  return ask ? <Popup ask={ask} onClose={close} /> : null;
}

// Hover preview: a small line of the recent points beside the pointer after a short pause.
// Returns handlers to spread on the hovered element and the floating element to render.
export function useHoverPreview() {
  const s = useSettings();
  const [show, setShow] = useState<{ x: number; y: number; points: [string, number][]; text: string } | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const on = s.econ_hover_preview !== false;
  const bind = (points: [string, number][], text: string) => on && points.length > 1 ? {
    onMouseEnter: (e: React.MouseEvent) => {
      const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => setShow({ x: r.left, y: r.bottom + 4, points, text }), 300);
    },
    onMouseLeave: () => { if (timer.current) clearTimeout(timer.current); setShow(null); },
  } : {};
  const el = show ? (
    <div className="card" role="tooltip" style={{ position: "fixed", left: Math.min(show.x, (typeof window !== "undefined" ? window.innerWidth : 1200) - 240),
      top: show.y, zIndex: 50, padding: "6px 8px", pointerEvents: "none", boxShadow: "0 2px 8px rgba(0,0,0,.15)" }}>
      <MiniLine points={show.points} />
      <div className="small muted">{show.text} · click for full history</div>
    </div>
  ) : null;
  return { bind, el };
}

function MiniLine({ points, width = 220, height = 60 }: { points: [string, number][]; width?: number; height?: number }) {
  const xs = points.map((p) => px(p[0])), vs = points.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), lo = Math.min(...vs), hi = Math.max(...vs);
  const pts = points.map((p, i) => `${(((xs[i] - x0) / (x1 - x0 || 1)) * (width - 4) + 2).toFixed(1)},${(height - 2 - ((p[1] - lo) / (hi - lo || 1)) * (height - 4)).toFixed(1)}`).join(" ");
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true">
      <polyline points={pts} fill="none" stroke="var(--accent, #1f5fbf)" strokeWidth="1.6" />
    </svg>
  );
}
