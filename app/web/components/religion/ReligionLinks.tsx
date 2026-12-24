"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import type * as echarts from "echarts";
import CardAsk from "@/components/CardAsk";
import EChart from "@/components/EChart";
import Flag from "@/components/Flag";
import Grid from "@/components/Grid";
import ResearchNote from "@/components/ResearchNote";
import { openAsk } from "@/lib/ai";
import { api, type RelConflicts, type RelLinkDot, type RelLinks, type RelLinksGrid, type RelLinksMeta, type RelLinksSplits, type RelLinkStep } from "@/lib/api";
import { cssVar, seriesColor } from "@/lib/colors";
import { useEntityNames } from "@/lib/flags";
import { FIXED_ENTITY } from "@/lib/look";

// Religion > Links: one religion measure against one outcome, country by country, and how much of the link is
// left once income, temperature, region (and any other ticked factor) are taken into account. Cards: the ladder
// of fairer and fairer measurements, what explains the differences, the dots before and after, every measure
// against every outcome, like-for-like countries, and armed conflicts fought over religious claims (RELAC).

export type LinksState = { measure: string; outcome: string; account: string[]; lo: number; hi: number };

const GRADE_TONE: Record<string, string> = { strong: "var(--ink)", some: "var(--ink)", weak: "var(--ink-2)", none: "var(--muted)",
  unclear: "var(--muted)", "too few": "var(--muted)" };
const PART_COLOR: Record<string, string> = { religion: "var(--series-7)", income: "var(--series-1)", temp: "var(--series-2)",
  region: "var(--series-3)", school: "var(--series-4)", oil: "var(--series-8)", pop: "var(--series-5)", democracy: "var(--series-6)",
  ethnic: "#8a6d3b" };

const sign = (v: number | null | undefined, d = 2) => (v === null || v === undefined ? "–" : `${v > 0 ? "+" : ""}${v.toFixed(d)}`);

export function FactorChips({ factors, on, toggle }: { factors: { id: string; name: string }[]; on: string[]; toggle: (f: string) => void }) {
  return (
    <div className="chips-row small" style={{ gap: 6, marginTop: 6 }}>
      <span className="muted">Take into account:</span>
      {factors.map((f) => (
        <button key={f.id} className={`chip${on.includes(f.id) ? " on" : ""}`} aria-pressed={on.includes(f.id)} onClick={() => toggle(f.id)}>
          <i className="dot" style={{ background: PART_COLOR[f.id] }} /> {f.name}{on.includes(f.id) ? " ✓" : ""}</button>
      ))}
    </div>
  );
}

export default function ReligionLinks({ state, set }: { state: LinksState; set: (s: Partial<LinksState>) => void }) {
  const [meta, setMeta] = useState<RelLinksMeta | null>(null);
  const [d, setD] = useState<RelLinks | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [grid, setGrid] = useState<RelLinksGrid | null>(null);
  const [splits, setSplits] = useState<RelLinksSplits | null>(null);
  const [conf, setConf] = useState<RelConflicts | null>(null);
  const [other, setOther] = useState("");
  const [cols, setCols] = useState<"quick" | "top">("quick");
  const [topOuts, setTopOuts] = useState<string | null>(null);
  const account = state.account.join(",");
  useEffect(() => { api.religionLinksMeta().then(setMeta).catch((e) => setErr(String(e.message || e))); api.religionConflicts().then(setConf).catch(() => setConf(null)); }, []);
  useEffect(() => {
    let live = true;
    setD(null);
    api.religionLinks(state.measure, state.outcome, account, state.lo, state.hi)
      .then((x) => { if (live) { setD(x); setErr(null); } }).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [state.measure, state.outcome, account, state.lo, state.hi]);
  useEffect(() => {
    let live = true;
    api.religionLinksSplits(state.measure, account, state.lo, state.hi).then((x) => live && setSplits(x)).catch(() => live && setSplits(null));
    return () => { live = false; };
  }, [state.measure, account, state.lo, state.hi]);
  useEffect(() => { // "top seven" columns: the strongest links left for the chosen measure in Lines up with
    if (cols !== "top") { setTopOuts(null); return; }
    let live = true;
    api.religionScan(state.measure, account).then((x) => {
      if (!live) return;
      const keep = x.rows.filter((r) => ["holds", "appears", "flips"].includes(r.status));
      setTopOuts((keep.length >= 3 ? keep : x.rows).slice(0, 7).map((r) => r.id).join(","));
    }).catch(() => live && setTopOuts(null));
    return () => { live = false; };
  }, [cols, state.measure, account]);
  useEffect(() => {
    let live = true;
    if (cols === "top" && !topOuts) return;
    api.religionLinksGrid(account, state.lo, state.hi, cols === "top" ? topOuts ?? undefined : undefined)
      .then((x) => live && setGrid(x)).catch(() => live && setGrid(null));
    return () => { live = false; };
  }, [account, state.lo, state.hi, cols, topOuts]);

  if (err && !d) return <p className="error">{err}</p>;
  if (!meta) return <p className="muted">Loading…</p>;
  const quick = meta.outcomes.some((o) => o.id === state.outcome);
  const toggle = (f: string) => set({ account: state.account.includes(f) ? state.account.filter((x) => x !== f) : [...state.account, f] });

  return (
    <Grid>
      <div className="card">
        <div className="chips-row small" style={{ gap: 10 }}>
          <label>Religion measure <select value={state.measure} onChange={(e) => set({ measure: e.target.value })} aria-label="Religion measure">
            {meta.measures.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></label>
          <label>Compared with <select value={quick ? state.outcome : "_other"} aria-label="Compared with"
            onChange={(e) => e.target.value !== "_other" && set({ outcome: e.target.value })}>
            {meta.outcomes.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
            <option value="_other">Any other indicator…</option></select></label>
          {!quick && <span className="muted">{state.outcome}</span>}
          <form onSubmit={(e) => { e.preventDefault(); if (other.trim()) set({ outcome: other.trim() }); }} style={{ display: "inline-flex", gap: 4 }}>
            <input value={other} onChange={(e) => setOther(e.target.value)} placeholder="indicator id, e.g. corruption_wgi" aria-label="Other indicator" style={{ width: 200 }} />
            <button type="submit" className="link">Use</button>
          </form>
          <label>Years <input type="number" value={state.lo} min={1945} max={state.hi} onChange={(e) => set({ lo: +e.target.value })} style={{ width: 70 }} aria-label="From year" />
            {" "}to <input type="number" value={state.hi} min={state.lo} max={2030} onChange={(e) => set({ hi: +e.target.value })} style={{ width: 70 }} aria-label="To year" /></label>
        </div>
        <FactorChips factors={meta.factors} on={state.account} toggle={toggle} />
      </div>

      <Ladder d={d} />
      <Splits splits={splits} current={d} />
      <Dots d={d} />
      <MeasureGrid grid={grid} state={state} set={set} cols={cols} setCols={setCols} />
      <Pairs d={d} />
      <Conflicts conf={conf} />
    </Grid>
  );
}

export function Ladder({ d, research = "page.religion.links" }: { d: RelLinks | null; research?: string | null }) {
  if (!d) return <div className="card"><p className="muted small">Working it out…</p></div>;
  return (
    <div className="card">
      <div className="card-head">
        <h3>How strong is the link, and how much is left? ({d.n} countries, {d.lo}-{d.hi})</h3>
        <span style={{ display: "inline-flex", gap: 10 }}>
          {research && <ResearchNote at={research} />}
          <CardAsk onAsk={() => openAsk({ title: `${d.measure.name} and ${d.outcome.name}`, parts: [{ key: "data", kind: "data", label: "The link measured each way",
            text: d.ladder.map((s) => `${s.label}: ${sign(s.b)} (90% range ${sign(s.lo)} to ${sign(s.hi)}), ${s.grade}, ${s.n} countries`).join("\n") +
              (d.reading ? `\n\n${d.reading}` : "") }] })} />
        </span>
      </div>
      {d.n < 8 ? <p className="muted small">Too few countries have both figures for these years. Try a longer span or another figure (some, such as
        Pew&apos;s restrictions, need a hand-saved file; see <Link href="/data">Data status</Link>).</p> : (
        <>
          <div style={{ display: "grid", gap: 6, maxWidth: 860 }}>
            {d.ladder.map((s) => <Rung key={s.key} s={s} />)}
          </div>
          {d.reading && <p style={{ borderLeft: "3px solid var(--series-7)", padding: "4px 10px", background: "var(--surface-2)", maxWidth: 860 }}>{d.reading}</p>}
        </>)}
      <p className="caption">Each bar is the same link measured a fairer way: a standardised slope (how many spreads the outcome moves for one spread more of the
        measure; -1 to +1 in practice, centre line none), with its 90% range from re-sampling countries as the thin line. &quot;After&quot; holds the named factor level
        (income per head logged, region as eight world regions). &quot;Within countries&quot; compares each country only with itself over 5-year steps.
        {d.logged ? " The outcome is very uneven between countries, so it is logged first." : ""} Grades are strict: a range that crosses zero is unclear.
        Patterns, not proof of cause.</p>
    </div>
  );
}

function Rung({ s }: { s: RelLinkStep }) {
  const pos = (v: number) => `${50 + Math.max(-1, Math.min(1, v)) * 50}%`;
  const b = s.b ?? 0;
  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0,15em) minmax(0,1fr) 7.5em", gap: 10, alignItems: "center", fontSize: "0.85rem" }}>
      <span>{s.label}</span>
      <div style={{ position: "relative", height: 20, background: "var(--surface-2)", borderRadius: 4 }}>
        <span style={{ position: "absolute", left: "50%", top: -3, bottom: -3, borderLeft: "1px solid var(--ink-2)" }} />
        {s.b !== null && <span style={{ position: "absolute", top: 3, bottom: 3, left: b < 0 ? pos(b) : "50%", width: `${Math.min(1, Math.abs(b)) * 50}%`,
          background: s.key === "within" ? "var(--series-4)" : "var(--series-7)", borderRadius: 3, opacity: s.grade === "unclear" ? 0.55 : 1 }} />}
        {s.lo !== null && s.hi !== null && <span style={{ position: "absolute", top: 9, height: 2, background: "var(--ink-2)", left: pos(s.lo),
          width: `calc(${pos(s.hi)} - ${pos(s.lo)})` }} />}
      </div>
      <span style={{ textAlign: "right", fontVariantNumeric: "tabular-nums", color: GRADE_TONE[s.grade] }}>{sign(s.b)} <span className="small">{s.grade}</span></span>
    </div>
  );
}

function SplitBar({ parts, shared, unexplained }: { parts: { key: string; label: string; share: number }[]; shared: number; unexplained: number }) {
  const all = [...parts.map((p) => ({ ...p, color: PART_COLOR[p.key] ?? "var(--series-8)" })),
    { key: "shared", label: "Together, can't separate", share: shared, color: "#b9b3a9" },
    { key: "none", label: "Not explained", share: unexplained, color: "var(--surface-2)" }];
  return (
    <div style={{ display: "flex", height: 26, borderRadius: 4, overflow: "hidden", fontSize: "0.72rem", maxWidth: 900, border: "1px solid var(--border)" }}>
      {all.filter((p) => p.share > 0).map((p) => (
        <span key={p.key} title={`${p.label}: ${p.share.toFixed(1)}%`} style={{ width: `${p.share}%`, background: p.color, color: p.key === "none" ? "var(--ink-2)" : "#fff",
          display: "flex", alignItems: "center", justifyContent: "center", whiteSpace: "nowrap", overflow: "hidden" }}>{p.share >= 6 ? `${Math.round(p.share)}%` : ""}</span>
      ))}
    </div>
  );
}

function Splits({ splits, current }: { splits: RelLinksSplits | null; current: RelLinks | null }) {
  const rows = useMemo(() => {
    const r = [...(splits?.rows ?? [])];
    if (current?.split && !r.some((x) => x.outcome === current.outcome.id)) r.unshift({ outcome: current.outcome.id, name: current.outcome.name, n: current.n, ...current.split });
    return r;
  }, [splits, current]);
  if (!rows.length) return null;
  const keys = rows[0].parts;
  return (
    <div className="card">
      <div className="card-head">
        <h3>What explains the differences between countries</h3>
        <CardAsk onAsk={() => openAsk({ title: "What explains the differences between countries", parts: [{ key: "data", kind: "data", label: "Split by outcome",
          text: rows.map((r) => `${r.name}: ${r.parts.map((p) => `${p.label} ${p.share}%`).join(", ")}, together ${r.shared}%, not explained ${r.unexplained}%`).join("\n") }] })} />
      </div>
      {rows.map((r) => (
        <div key={r.outcome} style={{ margin: "8px 0" }}>
          <div className="small" style={{ marginBottom: 2, fontWeight: r.outcome === current?.outcome.id ? 600 : 400 }}>{r.name} <span className="muted">({r.n} countries;
            religion alone would seem to explain {Math.round(r.religion_alone)}%)</span></div>
          <SplitBar parts={r.parts} shared={r.shared} unexplained={r.unexplained} />
        </div>
      ))}
      <div className="chips-row small" style={{ marginTop: 6 }}>
        {keys.map((p) => <span key={p.key}><i className="dot" style={{ background: PART_COLOR[p.key] }} /> {p.label} on its own</span>)}
        <span><i className="dot" style={{ background: "#b9b3a9" }} /> Together, can&apos;t separate</span>
        <span><i className="dot" style={{ background: "var(--surface-2)", border: "1px solid var(--border)" }} /> Not explained</span>
      </div>
      <p className="caption">&quot;On its own&quot; is what is lost when that factor is left out, so it is the part only it explains. Factors that travel together (hot and poor,
        or one region&apos;s religion and history) explain a lot jointly, which can&apos;t be pulled apart: that is the grey part. Shares of the differences
        between countries (R²).</p>
    </div>
  );
}

function Dots({ d }: { d: RelLinks | null }) {
  const nameOf = useEntityNames();
  const regionName = useMemo(() => Object.fromEntries((d?.regions ?? []).map((r) => [r.id, r.name])), [d]);
  const option = useCallback((left: boolean): echarts.EChartsOption => {
    const dots = d?.dots ?? [];
    const regs = (d?.regions ?? []).map((r) => r.id);
    const pt = (p: RelLinkDot) => (left ? [p.x, p.y] : [p.rx, p.ry]);
    return {
      grid: { left: 52, right: 16, top: 16, bottom: 44 },
      tooltip: { trigger: "item", formatter: (x) => { const p = (x as unknown as { data: { e: string; raw: RelLinkDot } }).data; return `${nameOf(p.e)}<br/>${d?.measure.name}: ${p.raw.x}<br/>${d?.outcome.name}: ${d?.logged ? `${Math.expm1(p.raw.y).toFixed(2)}` : p.raw.y}${left ? "" : `<br/>Left over: ${p.raw.rx}, ${p.raw.ry}`}`; } },
      xAxis: { type: "value", scale: true, name: left ? d?.measure.name : `${d?.measure.name}, left over`, nameLocation: "middle", nameGap: 26, splitLine: { show: false } },
      yAxis: { type: "value", scale: true, name: left ? `${d?.outcome.name}${d?.logged ? " (log)" : ""}` : "Outcome, left over", nameLocation: "middle", nameGap: 38 },
      series: [
        ...regs.map((r, i) => ({ type: "scatter" as const, name: regionName[r], symbolSize: 7, itemStyle: { color: seriesColor(i), opacity: 0.75 },
          data: dots.filter((p) => p.region === r && !FIXED_ENTITY[p.entity_id]).map((p) => ({ value: pt(p), e: p.entity_id, raw: p })) })),
        { type: "scatter" as const, name: "Key countries", symbolSize: 11, z: 5,
          data: dots.filter((p) => FIXED_ENTITY[p.entity_id]).map((p) => ({ value: pt(p), e: p.entity_id, raw: p, itemStyle: { color: cssVar(FIXED_ENTITY[p.entity_id]) },
            label: { show: true, position: "right" as const, formatter: p.entity_id, fontSize: 10 } })) },
      ],
    };
  }, [d, nameOf, regionName]);
  const leftOpt = useCallback(() => option(true), [option]);
  const rightOpt = useCallback(() => option(false), [option]);
  if (!d || d.n < 8) return null;
  return (
    <div className="card">
      <div className="card-head"><h3>Dots before and after</h3>
        <CardAsk onAsk={() => openAsk({ title: `Dots: ${d.measure.name} and ${d.outcome.name}`, parts: [{ key: "data", kind: "data", label: "Countries",
          text: d.dots.map((p) => `${p.entity_id}: ${p.x}, ${p.y}; left over ${p.rx}, ${p.ry}`).join("\n") }] })} /></div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 380px), 1fr))", gap: 12 }}>
        <div><div className="small" style={{ fontWeight: 600 }}>Plain</div><EChart option={leftOpt} height={320} label="Religion measure against outcome, plain" /></div>
        <div><div className="small" style={{ fontWeight: 600 }}>After {d.factors.map((f) => f.name.toLowerCase()).join(", ") || "nothing"}</div>
          <EChart option={rightOpt} height={320} label="Religion measure against outcome, after the other factors" /></div>
      </div>
      <p className="caption">One dot per country, coloured by region; New Zealand, Australia, the UK and the US in their own colours. On the right, the ticked factors
        are taken out of both sides, so what is left is the part they can&apos;t explain: if the cloud on the right has no slope, religion adds little.</p>
    </div>
  );
}

function MeasureGrid({ grid, state, set, cols, setCols }: { grid: RelLinksGrid | null; state: LinksState; set: (s: Partial<LinksState>) => void;
  cols: "quick" | "top"; setCols: (c: "quick" | "top") => void }) {
  if (!grid) return null;
  const cell = (m: string, o: string) => grid.cells.find((c) => c.measure === m && c.outcome === o);
  const bg = (v: number | null) => {
    if (v === null) return "transparent";
    const a = Math.min(1, Math.abs(v) / 0.5) * 0.7;
    return v > 0 ? `rgba(200,55,30,${a})` : `rgba(31,95,191,${a})`;
  };
  return (
    <div className="card">
      <div className="card-head"><h3>Every religion measure against every outcome</h3>
        <div className="seg small" role="group" aria-label="Columns">
          <button className={cols === "quick" ? "on" : ""} aria-pressed={cols === "quick"} onClick={() => setCols("quick")}>Quick list</button>
          <button className={cols === "top" ? "on" : ""} aria-pressed={cols === "top"} onClick={() => setCols("top")}>Top 7 for the chosen measure</button>
        </div>
        <CardAsk onAsk={() => openAsk({ title: "Religion measures against outcomes", parts: [{ key: "data", kind: "data", label: "Plain and after",
          text: grid.cells.filter((c) => c.raw !== null).map((c) => `${c.measure} vs ${c.outcome}: plain ${sign(c.raw)}, after ${sign(c.after)}${c.flag ? ` (${c.flag})` : ""}`).join("\n") }] })} /></div>
      <div style={{ overflowX: "auto" }}>
        <table className="small">
          <thead><tr><th />{grid.outcomes.map((o) => <th key={o.id} style={{ fontSize: "0.75rem", minWidth: 90 }}>{o.name.split(" (")[0]}</th>)}</tr></thead>
          <tbody>{grid.measures.map((m) => (
            <tr key={m.id}><th style={{ fontWeight: 500, textAlign: "left" }}>{m.name.split(" (")[0]}</th>
              {grid.outcomes.map((o) => {
                const c = cell(m.id, o.id);
                const on = state.measure === m.id && state.outcome === o.id;
                return (
                  <td key={o.id} style={{ background: bg(c?.after ?? null), textAlign: "center", cursor: c?.raw !== null ? "pointer" : undefined,
                    outline: on ? "2px solid var(--ink)" : undefined, fontVariantNumeric: "tabular-nums" }}
                    onClick={() => c?.raw !== null && set({ measure: m.id, outcome: o.id })} title={c ? `${c.n} countries` : ""}>
                    {c?.raw === null || !c ? <span className="muted">–</span> : <>
                      <span className="muted" style={{ fontSize: "0.72rem" }}>{sign(c.raw)}</span> {sign(c.after)}
                      {c.flag && <span style={{ display: "block", fontSize: "0.68rem" }} className="muted">{c.flag}</span>}</>}
                  </td>);
              })}</tr>))}
          </tbody>
        </table>
      </div>
      <p className="caption">Each cell: the plain link small and grey, then the link after {grid.factors.map((f) => f.name.toLowerCase()).join(", ") || "nothing"}, coloured
        (red: more of the measure goes with more of the outcome; blue: with less). &quot;Mostly goes&quot; marks a link that shrinks to under a third; &quot;flips&quot; one that
        changes sign. Click a cell to open it above. A dash: too few countries have both figures.</p>
    </div>
  );
}

function Pairs({ d }: { d: RelLinks | null }) {
  const nameOf = useEntityNames();
  if (!d || d.n < 8) return null;
  const unit = (v: number) => (Math.abs(v) >= 100 ? v.toFixed(0) : Math.abs(v) >= 10 ? v.toFixed(1) : v.toFixed(2));
  return (
    <div className="card">
      <div className="card-head"><h3>Like-for-like countries</h3>
        <CardAsk onAsk={() => openAsk({ title: "Like-for-like countries", parts: [{ key: "data", kind: "data", label: "Pairs",
          text: d.pairs.map((p) => `${nameOf(p.a)} (${p.xa}) vs ${nameOf(p.b)} (${p.xb}): ${p.ya} vs ${p.yb}`).join("\n") }] })} /></div>
      {!d.pairs.length ? <p className="muted small">No two countries are alike on the ticked factors yet far apart on the measure. Untick a factor to widen the search.</p> : (
        <div style={{ overflowX: "auto" }}><table className="small">
          <thead><tr><th>More of the measure</th><th>Less</th><th style={{ textAlign: "right" }}>{d.measure.name}</th>
            <th style={{ textAlign: "right" }}>{d.outcome.name}</th></tr></thead>
          <tbody>{d.pairs.map((p) => (
            <tr key={p.a + p.b}>
              <td><Link href={`/entity/${p.a}#religion`}><Flag id={p.a} />{nameOf(p.a)}</Link></td>
              <td><Link href={`/entity/${p.b}#religion`}><Flag id={p.b} />{nameOf(p.b)}</Link></td>
              <td style={{ textAlign: "right" }}>{unit(p.xa)} / {unit(p.xb)}</td>
              <td style={{ textAlign: "right", fontWeight: 600 }}>{unit(p.ya)} / {unit(p.yb)}</td>
            </tr>))}</tbody>
        </table></div>)}
      <p className="caption">Pairs alike on {d.factors.map((f) => f.name.toLowerCase()).join(", ") || "nothing ticked"} (same region where region is ticked) but at least
        1.2 spreads apart on the measure, closest matches first. A plain check that doesn&apos;t lean on a model; a few pairs prove nothing either way.</p>
    </div>
  );
}

function Conflicts({ conf }: { conf: RelConflicts | null }) {
  const option = useCallback((): echarts.EChartsOption => {
    const ys = conf?.years ?? [];
    return {
      grid: { left: 44, right: 12, top: 24, bottom: 28 }, legend: { top: 0, textStyle: { fontSize: 11 } },
      tooltip: { trigger: "axis", valueFormatter: (v) => `${Number(v).toFixed(0)}%` },
      xAxis: { type: "category", data: ys.map((y) => String(y.year)) },
      yAxis: { type: "value", max: 100, axisLabel: { formatter: "{value}%" } },
      series: [
        { type: "bar", name: "Over religious claims", itemStyle: { color: cssVar("--series-7") }, data: ys.map((y) => (y.conflicts ? (y.claims / y.conflicts) * 100 : null)) },
        { type: "line", name: "Sides of different religions", symbolSize: 3, itemStyle: { color: cssVar("--series-4") }, data: ys.map((y) => (y.conflicts ? (y.identity / y.conflicts) * 100 : null)) },
      ],
    };
  }, [conf]);
  return (
    <div className="card">
      <div className="card-head"><h3>Wars fought over religion, 1975-2015</h3>
        <span style={{ display: "inline-flex", gap: 10 }}><ResearchNote at="page.religion.conflicts" />
          {conf?.years.length ? <CardAsk onAsk={() => openAsk({ title: "Armed conflicts over religious claims", parts: [{ key: "data", kind: "data", label: "By year",
            text: conf.years.map((y) => `${y.year}: ${y.conflicts} conflicts, ${y.claims} over religious claims, ${y.identity} between sides of different religions`).join("\n") }] })} /> : null}</span></div>
      {!conf?.years.length ? <p className="muted small">Not loaded yet. Download Relac-JCRrep.xlsx from the journal&apos;s figshare page into <code>var\manual\relac</code> (Data status has
        the link), then run <code>.\load.bat relac</code> or <code>.\refresh.bat</code>.</p> : (
        <EChart option={option} height={260} label="Share of armed conflicts over religious claims, by year" />)}
      <p className="caption">Share of each year&apos;s UCDP armed conflicts that RELAC marks as fought over religious claims (what the sides fight over is put in religious
        terms) and as fought between sides that mostly belong to different religions. The &quot;Years with a conflict over religious claims&quot; outcome above and
        each country page&apos;s strip use the same marks. Pew&apos;s government restrictions and social hostilities scores (2007-2022) are religion measures above
        once its file is saved in <code>var\manual\pew_restrictions</code>. <ResearchNote at="page.religion.restrictions" label="About Pew's scores" /></p>
    </div>
  );
}
