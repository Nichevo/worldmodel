"use client";

import { Suspense, useEffect, useState } from "react";
import Grid from "@/components/Grid";
import { openHistory } from "@/components/HistoryPopup";
import { dayText } from "@/lib/format";
import { fig, news, type RecordRow } from "@/lib/whatsnew";
import { useSettings } from "@/lib/settings";

// The Records board: every series whose latest figure is the highest or lowest ever (with ten years or more
// before it) or in ten years, newest first. Key countries and the world by default; every country on a switch.
const KINDS: [string, string][] = [["", "All"], ["high", "Highest ever"], ["low", "Lowest ever"], ["high10", "Highest in 10 years"], ["low10", "Lowest in 10 years"]];
const FREQS: [string, string][] = [["", "Any"], ["D", "Daily"], ["W", "Weekly"], ["M", "Monthly"], ["Q", "Quarterly"], ["A", "Yearly"]];

const STEP = 150; // rows drawn at a time

// The unit in words, where neither the figure (%, $, people) nor the name says it.
const unitText = (r: RecordRow) => (!r.unit || /^%|percent|US\$|dollars|^(persons|number|count)$/i.test(r.unit) || r.indicator_name.includes(r.unit) ? "" : r.unit);

function Spark({ v, hi }: { v: number[]; hi: boolean }) {
  if (v.length < 2) return null;
  const lo = Math.min(...v), top = Math.max(...v), w = 80, h = 22;
  const pts = v.map((x, i) => `${(i / (v.length - 1)) * w},${h - 2 - ((x - lo) / (top - lo || 1)) * (h - 4)}`).join(" ");
  return <svg width={w} height={h} aria-hidden="true"><polyline points={pts} fill="none" stroke={hi ? "var(--bad)" : "var(--series-1)"} strokeWidth="1.6" /></svg>;
}

function RecordsView() {
  const s = useSettings();
  const [scope, setScope] = useState<string | null>(null);
  const [kind, setKind] = useState("");
  const [freq, setFreq] = useState("");
  const [topic, setTopic] = useState("");
  const [q, setQ] = useState("");
  const [most, setMost] = useState(STEP);
  const [d, setD] = useState<{ items: RecordRow[]; topics: string[]; count: number } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const sc = scope ?? s.records_scope ?? "key";
  useEffect(() => {
    setD(null);
    setMost(STEP);
    news.records({ scope: sc, kind: kind || undefined, freq: freq || undefined, topic: topic || undefined, limit: 1000 })
      .then((x) => { setD(x); setErr(null); }).catch((e) => setErr(String(e.message || e)));
  }, [sc, kind, freq, topic]);
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const rows = (d?.items ?? []).filter((r) => words.every((w) => `${r.indicator_name} ${r.name}`.toLowerCase().includes(w)));
  return (
    <Grid>
      <div className="title-row"><h1>Records</h1><span className="muted small">the latest figure is a record</span></div>
      <section className="card">
        <div className="row wrap" style={{ gap: 10 }}>
          <div className="seg" role="group" aria-label="Which countries">
            {([["key", "Key countries"], ["all", "Every country"]] as const).map(([v, t]) => (
              <button key={v} className={sc === v ? "on" : ""} aria-pressed={sc === v} onClick={() => setScope(v)}>{t}</button>))}
          </div>
          <div className="seg" role="group" aria-label="Kind of record">
            {KINDS.map(([v, t]) => <button key={v} className={kind === v ? "on" : ""} aria-pressed={kind === v} onClick={() => setKind(v)}>{t}</button>)}
          </div>
          <label className="small">How often <select value={freq} onChange={(e) => setFreq(e.target.value)}>{FREQS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select></label>
          <label className="small">Topic <select value={topic} onChange={(e) => setTopic(e.target.value)}><option value="">Any</option>
            {(d?.topics ?? []).map((t) => <option key={t}>{t}</option>)}</select></label>
          <input type="search" placeholder="Filter" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Filter records" />
          {d && <span className="small muted">{rows.length.toLocaleString()} record{rows.length === 1 ? "" : "s"}</span>}
        </div>
        {err && <p className="error">{err}</p>}
        {!d ? <p className="muted">Looking through the figures{sc === "all" ? " of every country (this takes a while the first time after a build)" : ""}…</p> : !rows.length ? <p className="muted">No records match.</p> : (
          <div className="wide-table"><table className="summary-table">
            <thead><tr><th>Figure</th><th className="hide-narrow">Where</th><th className="num">Latest</th><th>Record</th><th>Last time</th><th>Ten years</th></tr></thead>
            <tbody>{rows.slice(0, most).map((r) => (
              <tr key={`${r.indicator_id}:${r.entity_id}`}>
                <td><button className="link" onClick={() => openHistory({ indicator: r.indicator_id, entity: r.entity_id, name: r.name, label: r.indicator_name, unit: r.unit, decimals: r.decimals })}>{r.indicator_name}</button><span className="only-narrow small"> · {r.name}</span>
                  {!!r.also?.length && <div className="small muted" title={r.also.join("\n")}>and {r.also.slice(0, 2).join(", ")}{r.also.length > 2 ? ` and ${r.also.length - 2} more like it` : ""}</div>}</td>
                <td className="hide-narrow">{r.name}</td>
                <td className="num"><b>{fig(r.value, r.unit, r.decimals)}</b> <span className="muted small">{r.period}</span>
                  {unitText(r) && <div className="muted small">{unitText(r)}</div>}</td>
                <td><span className={`pill ${r.kind.startsWith("high") ? "state-failing" : "state-due"}`}>{r.kind_name}</span></td>
                <td className="small">{r.last_time ? (r.freq === "A" ? r.last_time.slice(0, 4) : dayText(r.last_time.slice(0, 7))) : `never (since ${r.since})`}</td>
                <td><Spark v={r.spark} hi={r.kind.startsWith("high")} /></td>
              </tr>))}</tbody>
          </table>
            {rows.length > most && <p><button onClick={() => setMost(most + STEP)}>Show {Math.min(STEP, rows.length - most)} more</button></p>}</div>
        )}
        <p className="caption">A record counts only for figures with ten years or more before the latest one, and only while that figure is recent
          (10 days for daily figures, 3 weeks for weekly, 2½ months for monthly, 5 months for quarterly, 2 years for yearly), so a market
          setting a new high every day still makes one row. A year, quarter or month that is not over is not counted. Each row opens the figure&apos;s history. Charts keep their record marks.</p>
      </section>
    </Grid>
  );
}

export default function Page() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><RecordsView /></Suspense>;
}
