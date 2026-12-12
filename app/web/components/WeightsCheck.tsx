"use client";

import Link from "next/link";
import { useMemo, useState } from "react";

// "Try other weights" for a score made of parts (Stress now, City stress). The weights a score uses are a choice, and
// the handbook on composite scores (OECD/JRC 2008) says to show what other reasonable choices give. Pick a weight for each
// part and see the new order beside the old; and a quick check: 300 random sets of weights (each part 0.5 to 2 times its
// own) and how much the top 10 changes. `missing`: "zero" counts a part with no figure as 0 (Stress now), "skip" leaves
// it out of the mean (City stress).

export type WRow = { id: string; name: string; href?: string; parts: Record<string, number | null | undefined> };
export type WPart = { id: string; name: string; weight: number };
const STEPS = [0, 0.5, 1, 2, 3];

function scoreOf(r: WRow, parts: WPart[], w: Record<string, number>, missing: "zero" | "skip"): number | null {
  let sum = 0, tw = 0;
  for (const p of parts) {
    const v = r.parts[p.id];
    const wt = w[p.id] ?? p.weight;
    if (v === null || v === undefined) {
      if (missing === "zero") tw += wt;
      continue;
    }
    sum += wt * v;
    tw += wt;
  }
  return tw > 0 ? sum / tw : null;
}

function order(rows: WRow[], parts: WPart[], w: Record<string, number>, missing: "zero" | "skip"): { id: string; s: number }[] {
  return rows.map((r) => ({ id: r.id, s: scoreOf(r, parts, w, missing) }))
    .filter((x): x is { id: string; s: number } => x.s !== null)
    .sort((a, b) => b.s - a.s);
}

// A small fixed-seed random generator, so the check gives the same answer each time it opens.
function rng(seed: number) {
  return () => { seed = (seed * 1664525 + 1013904223) % 4294967296; return seed / 4294967296; };
}

export default function WeightsCheck({ rows, parts, missing, what = "countries", top = 10 }:
  { rows: WRow[]; parts: WPart[]; missing: "zero" | "skip"; what?: string; top?: number }) {
  const [open, setOpen] = useState(false);
  const [w, setW] = useState<Record<string, number>>({});
  const base = useMemo(() => order(rows, parts, {}, missing), [rows, parts, missing]);
  const baseRank = useMemo(() => new Map(base.map((x, i) => [x.id, i + 1])), [base]);
  const mine = useMemo(() => order(rows, parts, w, missing), [rows, parts, w, missing]);
  const names = useMemo(() => new Map(rows.map((r) => [r.id, r])), [rows]);
  const check = useMemo(() => {
    if (!open || base.length < top + 2) return null;
    const rand = rng(7);
    const top0 = new Set(base.slice(0, top).map((x) => x.id));
    const ranks = new Map<string, number[]>();
    let kept = 0;
    const N = 300;
    for (let i = 0; i < N; i++) {
      const ww: Record<string, number> = {};
      for (const p of parts) ww[p.id] = p.weight * Math.exp((rand() * 2 - 1) * Math.LN2);
      const o = order(rows, parts, ww, missing);
      kept += o.slice(0, top).filter((x) => top0.has(x.id)).length;
      o.slice(0, top * 3).forEach((x, k) => { const a = ranks.get(x.id) ?? []; a.push(k + 1); ranks.set(x.id, a); });
    }
    const spread = base.slice(0, top).map((x) => {
      const a = (ranks.get(x.id) ?? []).sort((p, q) => p - q);
      return { id: x.id, lo: a[Math.floor(a.length * 0.1)] ?? null, hi: a.length >= N * 0.9 ? a[Math.floor(a.length * 0.9)] : null };
    });
    return { kept: kept / N, spread };
  }, [open, base, rows, parts, missing, top]);

  if (parts.length < 2 || base.length < 3) return null;
  const changed = parts.some((p) => (w[p.id] ?? p.weight) !== p.weight);
  return (
    <details className="card small" onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary><b>Try other weights</b> <span className="muted">· how much the order depends on the weights chosen</span></summary>
      <div className="row" style={{ gap: 12, flexWrap: "wrap", margin: "8px 0" }}>
        {parts.map((p) => (
          <label key={p.id}>{p.name}{" "}
            <select value={w[p.id] ?? p.weight} onChange={(e) => setW({ ...w, [p.id]: +e.target.value })} aria-label={`Weight for ${p.name}`}>
              {[...new Set([...STEPS, p.weight])].sort((a, b) => a - b).map((s) => <option key={s} value={s}>{s === 0 ? "left out" : `× ${s}`}</option>)}
            </select></label>
        ))}
        {changed && <button className="link small" onClick={() => setW({})}>Back to the usual weights</button>}
      </div>
      {check && <p style={{ margin: "4px 0" }}>With 300 random sets of weights (each part from half to twice its usual weight), the top {top} kept
        on average <b>{check.kept.toFixed(1)} of its {top}</b> {what}. Under each of them, the usual top {top} ranged from:</p>}
      <table className="summary-table">
        <thead><tr><th>#</th><th>{changed ? "With your weights" : "Usual order"}</th><th className="num">Score</th><th className="num">Usual place</th>
          {check && !changed && <th>Range of places (most weight sets)</th>}</tr></thead>
        <tbody>{mine.slice(0, top).map((x, i) => {
          const r = names.get(x.id);
          const was = baseRank.get(x.id) ?? 0;
          const sp = check?.spread.find((s) => s.id === x.id);
          return (
            <tr key={x.id}><td>{i + 1}</td><td>{r?.href ? <Link href={r.href}>{r.name}</Link> : r?.name}</td><td className="num">{x.s.toFixed(1)}</td>
              <td className="num">{was}{was !== i + 1 ? <span style={{ color: was > i + 1 ? "var(--bad)" : "var(--good)" }}> {was > i + 1 ? "▲" : "▼"}</span> : null}</td>
              {check && !changed && <td>{sp?.lo ? `${sp.lo} to ${sp.hi ?? `below ${top * 3}`}` : ""}</td>}</tr>);
        })}</tbody>
      </table>
      <p className="caption">The weights are a choice, not a finding. Big gaps in score mean more than small differences in place.</p>
    </details>
  );
}
