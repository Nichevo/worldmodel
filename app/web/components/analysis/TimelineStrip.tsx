"use client";

// The country Timeline as a strip: one lane each for leaders (party colours), elections, the economy
// (recessions, booms, crises, inflation, debt), war and unrest, disasters, big episodes and your own
// milestones, on one shared line of years. Click a mark for its details.

import Link from "next/link";
import { useMemo, useState } from "react";
import { type EventRow } from "@/lib/api";
import { kindLabel, kindVar, sizeText, when, yearOf } from "@/lib/events";
import { termsOf } from "@/lib/parties";
import { localDay } from "@/lib/format";

const LANES: { key: string; label: string; kinds: string[] }[] = [
  { key: "leaders", label: "Leaders", kinds: ["leader"] },
  { key: "elections", label: "Elections", kinds: ["election"] },
  { key: "economy", label: "Economy", kinds: ["recession", "boom", "crisis", "inflation", "debt"] },
  { key: "war", label: "War and unrest", kinds: ["conflict", "coup", "crisiswatch", "outage"] },
  { key: "world", label: "On the world stage", kinds: ["un", "sanction", "imf", "trade_dispute", "treaty", "court", "summit"] },
  { key: "disasters", label: "Disasters", kinds: ["disaster", "epidemic", "transport", "pollution", "infrastructure", "pest", "animal_disease"] },
  { key: "episodes", label: "Episodes", kinds: ["episode", "notable", "independence", "invention", "sport"] },
  { key: "mine", label: "Laws and your milestones", kinds: ["law", "user"] },
];
const SPANS: [string, number | null][] = [["Since 1900", 1900], ["Since 1950", 1950], ["Since 1990", 1990], ["Since 2010", 2010], ["All", null]];

export default function TimelineStrip({ rows, off, entity }: { rows: EventRow[]; off: Set<string>; entity: string }) {
  const [since, setSince] = useState<number | null>(1950);
  const [open, setOpen] = useState<EventRow | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  const now = yearOf(localDay()) + 1;
  const terms = useMemo(() => { const g = termsOf(rows, "government"); return g.length ? g : termsOf(rows, "state"); }, [rows]);
  const lo = useMemo(() => {
    if (since !== null) return since;
    const ys = rows.map((r) => yearOf(r.start_date)).filter((y) => Number.isFinite(y));
    return Math.max(1500, Math.floor(Math.min(now - 10, ...ys) / 10) * 10);
  }, [rows, since, now]);
  const x = (y: number) => `${Math.max(0, Math.min(100, ((y - lo) / (now - lo)) * 100))}%`;
  const w = (a: number, b: number) => `${Math.max(0.35, ((Math.min(b, now) - Math.max(a, lo)) / (now - lo)) * 100)}%`;
  const ticks = useMemo(() => {
    const span = now - lo;
    const step = span > 300 ? 50 : span > 120 ? 20 : span > 50 ? 10 : 5;
    const out: number[] = [];
    for (let y = Math.ceil(lo / step) * step; y < now; y += step) out.push(y);
    return out;
  }, [lo, now]);
  const byLane = useMemo(() => LANES.map((l) => ({
    ...l,
    items: rows.filter((r) => l.kinds.includes(r.kind) && !off.has(r.kind) && l.key !== "leaders"
      && (yearOf(r.end_date ?? r.start_date) >= lo)),
  })), [rows, off, lo]);

  return (
    <div className="tl-strip">
      <div className="seg small" role="group" aria-label="Years shown" style={{ marginBottom: 8 }}>
        {SPANS.map(([label, y]) => (
          <button key={label} className={since === y ? "on" : ""} aria-pressed={since === y} onClick={() => setSince(y)}>{label}</button>
        ))}
      </div>
      <div className="tl-axis">
        {ticks.map((t) => <span key={t} style={{ left: x(t) }}>{t}</span>)}
      </div>
      {byLane.map((l) => {
        const leaders = l.key === "leaders";
        if (leaders ? !terms.length || off.has("leader") : !l.items.length) return null;
        return (
          <div className="tl-lane" key={l.key}>
            <div className="tl-label small">{l.label}</div>
            <div className="tl-track">
              {ticks.map((t) => <i key={t} className="tl-grid" style={{ left: x(t) }} />)}
              {leaders ? terms.filter((t) => t.x1 + 0.5 >= lo).map((t) => (
                <span key={t.from} className="tl-term" style={{ left: x(t.x0 + 0.5), width: w(t.x0 + 0.5, t.x1 + 0.5), background: t.color }}
                  title={`${t.leader} (${t.party}), ${t.from.slice(0, 4)} to ${t.to ? t.to.slice(0, 4) : "now"}`}
                  onMouseEnter={() => setHover(t.from)} onMouseLeave={() => setHover(null)}>
                  {hover === t.from || (t.x1 - t.x0) / (now - lo) > 0.06 ? t.leader.split(" ").slice(-1)[0] : ""}
                </span>
              )) : l.items.map((r) => {
                const a = yearOf(r.start_date), b = r.end_date ? yearOf(r.end_date) : a;
                const long = b - a >= 1;
                return (
                  <button key={`${r.event_id}|${r.entity_id}`} className={long ? "tl-bar" : "tl-dot"}
                    style={{ left: x(long ? a : a + 0.5), width: long ? w(a, b + 1) : undefined, background: kindVar(r.kind) }}
                    title={`${when(r)} · ${r.title}`} aria-label={`${when(r)}: ${r.title}`} onClick={() => setOpen(r)} />
                );
              })}
            </div>
          </div>
        );
      })}
      {open && (
        <div className="tl-open card small">
          <b>{when(open)}</b> · <span style={{ color: kindVar(open.kind) }}>{kindLabel(open.kind)}</span> ·{" "}
          {open.url ? <a href={open.url} target="_blank" rel="noreferrer">{open.title}</a> : open.title}
          {sizeText(open) ? <span className="ink-2"> · {sizeText(open)}</span> : null}
          {open.place ? <span className="muted"> · {open.place}</span> : null}
          {" · "}<Link href={`/events?tab=around&event=${encodeURIComponent(open.event_id)}&entity=${entity}`}>Around it</Link>
          {" · "}<Link href={`/compare?tab=periods&entity=${entity}&event=${encodeURIComponent(open.event_id)}`}>Before and after</Link>
          <button className="link" style={{ float: "right" }} onClick={() => setOpen(null)} aria-label="Close">×</button>
        </div>
      )}
    </div>
  );
}
