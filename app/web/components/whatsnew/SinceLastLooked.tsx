"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { openHistory } from "@/components/HistoryPopup";
import { ProblemReportButton } from "@/components/ProblemReport";
import { fig, news, type FigureOut, type WhatsNew } from "@/lib/whatsnew";

// "Since you last looked" at the top of the Briefing: economic figures out for your key countries (each against
// what the app expected), records, watch lines crossed, big Stress now moves and sources that broke. Each count
// opens its own list. days: look back that many days instead of since your last visit.
type Part = "figures" | "surprises" | "records" | "watch" | "moves" | "broke";

const ago = (iso: string | null) => {
  if (!iso) return "";
  const h = (Date.now() - new Date(iso).getTime()) / 3_600_000;
  return h < 1 ? "under an hour ago" : h < 48 ? `${Math.round(h)} hours ago` : `${Math.round(h / 24)} days ago`;
};
const when = (iso: string) => new Date(iso).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

export function surpriseText(f: FigureOut): string {
  if (f.surprise === "above") return "Surprise: above the 80% range";
  if (f.surprise === "below") return "Surprise: below the 80% range";
  if (f.surprise === "cut") return "Surprise: cut";
  if (f.surprise === "raised") return "Surprise: raised";
  if (!f.expected) return "";
  const { lo, hi } = f.expected;
  if (lo != null && hi != null && hi > lo && (f.value - lo < 0.15 * (hi - lo) || hi - f.value < 0.15 * (hi - lo))) return "At the edge";
  return "As expected";
}

export default function SinceLastLooked({ days, ready }: { days?: number; ready: boolean }) {
  const [d, setD] = useState<WhatsNew | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [part, setPart] = useState<Part>("figures");
  const [hidden, setHidden] = useState(false);
  useEffect(() => {
    if (!ready) return;
    news.since(days).then((x) => {
      setD(x);
      setErr(null);
      setPart(x.surprises ? "surprises" : x.figures.length ? "figures" : x.records.length ? "records" : x.watch.length ? "watch"
        : x.moves.length ? "moves" : x.broke.length ? "broke" : "figures");
    }).catch((e) => setErr(String(e.message || e)));
  }, [days, ready]);
  if (hidden) return null;
  if (err) return <p className="error small">Since you last looked: {err}</p>;
  if (!d) return <div className="card since-card"><b>Since you last looked</b> <span className="muted small">Working it out…</span></div>;
  const counts: [Part, number, string][] = [
    ["figures", d.figures.length, `${d.figures.length} figure${d.figures.length === 1 ? "" : "s"} out`],
    ["surprises", d.surprises, `${d.surprises} surprise${d.surprises === 1 ? "" : "s"}`],
    ["records", d.records.length, `${d.records.length} record${d.records.length === 1 ? "" : "s"}`],
    ["watch", d.watch.length, `${d.watch.length} watch line${d.watch.length === 1 ? "" : "s"} crossed`],
    ["moves", d.moves.length, `${d.moves.length} big move${d.moves.length === 1 ? "" : "s"}`],
    ["broke", d.broke.length, `${d.broke.length} source${d.broke.length === 1 ? "" : "s"} broke`],
  ];
  const nothing = counts.every(([, n]) => n === 0);
  const figs = part === "surprises" ? d.figures.filter((f) => f.surprise) : d.figures;
  return (
    <section className="card since-card" aria-label="Since you last looked">
      <div className="card-head">
        <h2 style={{ margin: 0 }}>Since you last looked</h2>
        <span className="small muted">
          {d.days ? `last ${d.days === 1 ? "day" : `${d.days} days`}` : d.previous ? `since ${when(d.since)} (${ago(d.since)})` : "your first visit: the last 7 days"}
          {" · "}<button className="link small" onClick={() => setHidden(true)}>Hide</button>
        </span>
      </div>
      {nothing ? <p className="muted small">Nothing new for your key countries yet: no economic figures out, no records, no watch lines crossed.</p> : <>
        <div className="chips-row since-chips" role="tablist">
          {counts.map(([k, n, label]) => (
            <button key={k} role="tab" aria-selected={part === k} className={`chip${part === k ? " on" : ""}${n === 0 ? " off" : ""}`}
              disabled={n === 0} onClick={() => setPart(k)}>{label}</button>
          ))}
        </div>
        {(part === "figures" || part === "surprises") && (
          <div className="since-table"><table className="summary-table">
            <thead><tr><th>Figure</th><th>Country</th><th className="num">Out</th><th className="num">Before</th><th className="num">We expected</th><th>How far off</th></tr></thead>
            <tbody>{figs.map((f) => (
              <tr key={`${f.entity_id}:${f.figure}`}>
                <td><button className="link" onClick={() => openHistory({ indicator: f.indicator_id, entity: f.entity_id, name: f.name, label: f.label, unit: f.unit, decimals: f.decimals })}>
                  {f.label}</button> <span className="muted small">({f.period})</span></td>
                <td>{f.name}</td>
                <td className="num"><b>{fig(f.value, f.unit, f.decimals)}</b></td>
                <td className="num">{fig(f.before, f.unit, f.decimals)}</td>
                <td className="num">{f.expected ? <>{fig(f.expected.mean, f.unit, f.decimals)}{f.expected.lo != null && f.expected.hi != null && f.figure !== "rate"
                  ? <span className="muted small"> ({fig(f.expected.lo, f.unit, f.decimals)} to {fig(f.expected.hi, f.unit, f.decimals)})</span> : null}</> : "–"}</td>
                <td>{surpriseText(f) && <span className={`pill ${f.surprise ? "state-failing" : surpriseText(f) === "As expected" ? "state-ok" : "state-due"}`}>{surpriseText(f)}</span>}</td>
              </tr>))}</tbody>
          </table></div>
        )}
        {(part === "figures" || part === "surprises") && <p className="caption">&ldquo;We expected&rdquo; is the app&apos;s own forecast of that figure from the ones before it (the forecast the history pop-up draws), with its 80% range. A policy rate counts as a surprise when it moved and the forecast said it would stay, or moved the other way.</p>}
        {part === "records" && (
          <ul className="since-list">{d.records.slice(0, 12).map((r) => (
            <li key={`${r.indicator_id}:${r.entity_id}`}><span className={`pill ${r.kind.startsWith("high") ? "state-failing" : "state-due"}`}>{r.kind_name}</span>{" "}
              <button className="link" onClick={() => openHistory({ indicator: r.indicator_id, entity: r.entity_id, name: r.name, label: r.indicator_name, unit: r.unit, decimals: r.decimals })}>
                {r.indicator_name}</button>, {r.name}: <b>{fig(r.value, r.unit, r.decimals)}</b> <span className="muted small">({r.period}{r.last_time ? `; last this ${r.kind.startsWith("high") ? "high" : "low"} in ${r.last_time.slice(0, 4)}` : ""})</span></li>))}
            <li><Link href="/records">The Records board</Link></li>
          </ul>
        )}
        {part === "watch" && (
          <ul className="since-list">{d.watch.map((w) => (
            <li key={w.id}><b>{w.title ?? (w.kind === "indicator" ? `${w.indicator} in ${w.entity}` : w.name ?? w.entity)}</b>: {w.text}</li>))}
            <li><Link href="/predictions?tab=watchlist">Your watchlist</Link></li>
          </ul>
        )}
        {part === "moves" && (
          <ul className="since-list">{d.moves.map((m) => (
            <li key={m.entity_id}>Stress now, <Link href={`/stress?pick=${m.entity_id}`}>{m.name}</Link>: {m.before.toFixed(1)} → <b>{m.now.toFixed(1)}</b>
              <span className="muted small"> ({m.change > 0 ? "+" : ""}{m.change.toFixed(1)} between {m.from} and {m.to})</span></li>))}
            <li><Link href="/outlook?tab=trouble">Trouble ahead: biggest moves</Link></li>
          </ul>
        )}
        {part === "broke" && (
          <ul className="since-list">{d.broke.map((b) => (
            <li key={b.source_id}><b>{b.name}</b> failed: <span className="small">{b.error}</span></li>))}
            <li className="small">The app keeps the last good data. <Link href="/data#sources-health">See every source</Link> · <ProblemReportButton what={`Sources that broke: ${d.broke.map((b) => `${b.source_id}: ${b.error}`).join("; ")}`} /></li>
          </ul>
        )}
      </>}
    </section>
  );
}
