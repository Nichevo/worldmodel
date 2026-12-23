"use client";

import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import AskButton from "@/components/AskButton";
import DeadEnd from "@/components/DeadEnd";
import { changeText } from "@/components/EconomyNowCard";
import Grid from "@/components/Grid";
import { openHistory } from "@/components/HistoryPopup";
import { api, type EconBoard } from "@/lib/api";
import { formatValue } from "@/lib/format";
import { logHistory } from "@/lib/history";
import { periodWords } from "@/lib/period";
import { useTabName } from "@/lib/tabname";

// A board for one economic figure: every country of a set over the last months (or quarters or
// years) as a heat table, the share of countries above a line over time, and the biggest moves on
// a year. Click a cell for the country's whole history. ?set=OECD&n=24&sort=latest|change|name&line=3
type Sort = "latest" | "change" | "name";

function Board() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const params = useSearchParams();
  const set = params.get("set") ?? "";
  const n = Number(params.get("n") ?? 24);
  const sort = (params.get("sort") ?? "latest") as Sort;
  const lineQ = params.get("line");
  const [d, setD] = useState<EconBoard | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useTabName(d?.figure.label);
  const [lineText, setLineText] = useState(lineQ ?? "");
  useEffect(() => {
    let live = true;
    setErr(null);
    api.economyBoard(id, { set: set || undefined, periods: n, line: lineQ ? Number(lineQ) : undefined })
      .then((x) => { if (live) { setD(x); setLineText((t) => t || String(x.line ?? "")); } })
      .catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [id, set, n, lineQ]);
  useEffect(() => { if (d) logHistory({ kind: "page", title: `Economy board: ${d.figure.label}`, url: `/economy/indicator/${id}`, detail: "page" }); }, [d, id]);
  const go = (next: Record<string, string>) => {
    const p = new URLSearchParams(params.toString());
    for (const [k, v] of Object.entries(next)) { if (v) p.set(k, v); else p.delete(k); }
    router.replace(`/economy/indicator/${id}${p.toString() ? `?${p}` : ""}`, { scroll: false });
  };
  const rows = useMemo(() => {
    const out = [...(d?.rows ?? [])];
    if (sort === "name") out.sort((a, b) => a.name.localeCompare(b.name));
    else if (sort === "change") out.sort((a, b) => Math.abs(b.change_year ?? 0) - Math.abs(a.change_year ?? 0));
    else out.sort((a, b) => b.latest.value - a.latest.value);
    return out;
  }, [d, sort]);
  const range = useMemo(() => {
    const vs = (d?.rows ?? []).flatMap((r) => r.points.map((p) => p[1])).sort((a, b) => a - b);
    return vs.length ? [vs[Math.floor(vs.length * 0.05)], vs[Math.floor(vs.length * 0.95)]] : [0, 1];
  }, [d]);
  if (err) return <DeadEnd what="economy figure" id={id} error={err} list={{ href: "/economy?tab=grid", label: "Every economy figure" }} />;
  if (!d) return <p className="muted">Loading…</p>;
  const f = d.figure;
  const fmt = (v: number) => formatValue(v, f.unit, f.decimals ?? 1);
  // Cell colour: blue for the better side of the line where the figure has a direction, else blue above / orange below.
  const colour = (v: number) => {
    const line = d.line ?? 0;
    const span = Math.max(Math.abs(range[1] - line), Math.abs(range[0] - line), 1e-9);
    const a = Math.min(0.55, (Math.abs(v - line) / span) * 0.55);
    let blue = v > line;
    if (f.good === "down") blue = v < line;
    else if (f.good && f.good !== "up" && !Number.isNaN(Number(f.good))) blue = Math.abs(v - Number(f.good)) <= Math.abs(line - Number(f.good));
    return `rgba(${blue ? "31,95,191" : "214,120,40"},${a.toFixed(2)})`;
  };
  const maxShare = Math.max(1, ...d.share.map((s) => s[1]));
  return (
    <Grid>
      <div className="title-row">
        <h1>{f.label}</h1>
        <AskButton title={f.label} parts={() => [{ key: "board", kind: "data", label: `${f.label}, ${d.set}`,
          text: ["Country,Latest,Period,Change on a year", ...rows.map((r) => `${r.name},${r.latest.value},${r.latest.period},${r.change_year ?? ""}`)].join("\n") }]} />
      </div>
      <p className="small muted" style={{ margin: 0 }}>
        <Link href="/economy">Economy</Link> › <Link href="/economy?tab=indicators">Indicators</Link> · {f.group} ·{" "}
        <Link href={`/indicator/${f.indicators[0]}`}>Map, full chart and sources</Link>
        {f.indicators.length > 1 && <> (also {f.indicators.slice(1).map((i, k) => <span key={i}>{k ? ", " : ""}<Link href={`/indicator/${i}`}>{i}</Link></span>)})</>}
      </p>
      <div className="chips-row" style={{ alignItems: "center" }}>
        {d.sets.map((s) => <button key={s} className={`chip${d.set === s ? " on" : ""}`} onClick={() => go({ set: s })}>{s}</button>)}
        <span style={{ flex: 1 }} />
        <span className="seg small" role="group" aria-label="How far back">
          {[12, 24, 60].map((k) => <button key={k} className={n === k ? "on" : ""} onClick={() => go({ n: String(k) })}>{k} {d.freq === "M" ? "months" : d.freq === "Q" ? "quarters" : "years"}</button>)}
        </span>
        <span className="seg small" role="group" aria-label="Sort">
          {([["latest", "By latest"], ["change", "By change"], ["name", "By name"]] as [Sort, string][]).map(([k, l]) =>
            <button key={k} className={sort === k ? "on" : ""} onClick={() => go({ sort: k === "latest" ? "" : k })}>{l}</button>)}
        </span>
      </div>
      <Grid className="two">
        <div className="card">
          <h3>Share of countries above {d.line != null ? fmt(d.line) : "the line"}</h3>
          <label className="small">Line <input type="number" step="any" value={lineText} style={{ width: 80 }}
            onChange={(e) => setLineText(e.target.value)} onBlur={() => go({ line: lineText })}
            onKeyDown={(e) => { if (e.key === "Enter") go({ line: lineText }); }} /></label>
          {!d.share.length ? <p className="small muted">Too few countries per period to count.</p> : (
            <svg width="100%" height="120" viewBox={`0 0 ${d.share.length * 12} 120`} preserveAspectRatio="none" role="img"
              aria-label="Share of countries above the line, by period">
              {d.share.map(([p, v, k], i) => (
                <rect key={p} x={i * 12 + 1} width={10} y={115 - (v / maxShare) * 110} height={(v / maxShare) * 110} fill="var(--accent, #1f5fbf)">
                  <title>{`${periodWords(p)}: ${v}% of ${k} countries`}</title>
                </rect>))}
            </svg>
          )}
          {d.share.length > 0 && <p className="caption">{periodWords(d.share[0][0])} to {periodWords(d.share[d.share.length - 1][0])}; latest {d.share[d.share.length - 1][1]}%.</p>}
        </div>
        <div className="card">
          <h3>Biggest moves on a year</h3>
          <table className="summary-table small"><tbody>{d.moves.map((m) => (
            <tr key={m.entity_id}>
              <td><Link href={`/economy/${m.entity_id}`}>{m.name}</Link></td>
              <td className="num"><b>{fmt(m.value)}</b></td>
              <td className="num">{changeText({ change: m.change_year, change_kind: f.change_kind, unit: f.unit, decimals: f.decimals })}</td>
            </tr>))}</tbody></table>
        </div>
      </Grid>
      <div className="card econ-grid" style={{ overflow: "auto", padding: 0, maxHeight: "75vh" }}>
        {!rows.length ? <p className="muted" style={{ padding: 12 }}>No country in {d.set} has a recent figure.</p> : (
          <table className="summary-table small">
            <thead><tr><th className="sticky-col">Country</th><th className="num">Latest</th>
              {d.columns.map((c) => <th key={c} className="num" style={{ fontWeight: 400 }}>{periodWords(c)}</th>)}</tr></thead>
            <tbody>{rows.map((r) => {
              const by = new Map(r.points);
              const open = () => openHistory({ indicator: r.indicator_id, entity: r.entity_id, name: r.name, label: f.label, unit: f.unit,
                decimals: f.decimals, source: r.source, good: f.good });
              return (
                <tr key={r.entity_id}>
                  <td className="sticky-col"><Link href={`/economy/${r.entity_id}`}>{r.name}</Link></td>
                  <td className="num" style={{ cursor: "pointer" }} onClick={open} title={`${periodWords(r.latest.period)} · ${r.source}`}>
                    <b>{fmt(r.latest.value)}</b>{r.freq !== d.freq && <div className="muted">{periodWords(r.latest.period)}</div>}</td>
                  {d.columns.map((c) => {
                    const v = by.get(c);
                    return <td key={c} className="num" style={{ background: v == null ? undefined : colour(v), cursor: "pointer" }}
                      onClick={open} title={v == null ? undefined : `${r.name}, ${periodWords(c)}: ${fmt(v)}`}>{v == null ? "" : v.toFixed(Math.min(1, f.decimals ?? 1))}</td>;
                  })}
                </tr>
              );
            })}</tbody>
          </table>
        )}
      </div>
      <p className="caption">{rows.length} countries in {d.set} with a figure from the last three years. Each country uses its first source with a recent figure
        ({f.indicators.join(", ")}). Shaded against the line: blue is the better side where the figure has one. Click a row for the whole history.</p>
    </Grid>
  );
}

export default function Page() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><Board /></Suspense>;
}
