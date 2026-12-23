"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import AskButton from "@/components/AskButton";
import DeadEnd from "@/components/DeadEnd";
import { Spark, changeText } from "@/components/EconomyNowCard";
import Grid from "@/components/Grid";
import { openHistory, useHoverPreview } from "@/components/HistoryPopup";
import { RevisionsCard } from "@/components/EconomyTrackers";
import { api, type EconCountry, type EconFigure } from "@/lib/api";
import { formatValue } from "@/lib/format";
import { logHistory } from "@/lib/history";
import { periodWords } from "@/lib/period";
import { useTabName } from "@/lib/tabname";

// A full economy page for one country: what the data says first, then every group of figures
// (growth, output by industry, jobs, wages, prices, money, trade, currency, government, taxes,
// business, consumers, housing, markets) with its findings, its rank among peers, small lines,
// the history pop-up on every figure, and links to the app's related pages.
const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-");

export default function EconomyCountryPage() {
  const { id } = useParams<{ id: string }>();
  const [d, setD] = useState<EconCountry | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useTabName(d?.name);
  const hover = useHoverPreview();
  useEffect(() => {
    let live = true;
    setD(null);
    api.economyCountry(id).then((x) => {
      if (!live) return;
      setD(x);
      logHistory({ kind: "page", title: `Economy: ${x.name}`, url: `/economy/${id}`, detail: "page" });
    }).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [id]);
  if (err) return <DeadEnd what="country" id={id} error={err} list={{ href: "/economy?tab=country", label: "Every country's economy" }} />;
  if (!d) return <p className="muted">Loading…</p>;
  const open = (f: EconFigure) => openHistory({ indicator: f.indicator_id, entity: d.entity, name: d.name, label: f.label, unit: f.unit,
    decimals: f.decimals, source: f.source, good: f.good, next: f.next ? { date: f.next.date, title: f.next.title, estimated: f.next.estimated } : null });
  const groups = d.groups.filter((g) => g.figures.length);
  return (
    <Grid>
      <div className="title-row">
        <h1>{d.name}: economy</h1>
        <AskButton title={`${d.name}: economy`} parts={() => [{ key: "figures", kind: "data", label: "Latest figures",
          text: groups.flatMap((g) => g.figures.map((f) => `${g.name}; ${f.label}: ${f.latest.value} ${f.unit} (${f.latest.period})`)).join("\n") },
          { key: "findings", kind: "highlight", label: "Findings", text: groups.flatMap((g) => g.findings).join("\n") }]} />
      </div>
      <p className="small muted" style={{ margin: 0 }}>
        <Link href="/economy">Economy</Link> › <Link href="/economy?tab=countries">Countries</Link> ·{" "}
        <Link href={`/entity/${d.entity}`}>Country page</Link> · <Link href={`/economy?tab=grid&set=${encodeURIComponent(d.peers === "OECD" ? "OECD" : "G20 and key")}`}>Against its peers</Link>
      </p>
      {d.count === 0 ? <p className="muted">No economic figures for {d.name} yet.</p> : (
        <>
          {d.top.length > 0 && (
            <div className="card">
              <h3>What the figures say</h3>
              <ul style={{ margin: 0, paddingLeft: 18 }}>{d.top.map((s, i) => <li key={i}>{s}</li>)}</ul>
              <p className="caption">Written from the figures below; ranks are among {d.peers}.</p>
            </div>
          )}
          <div className="chips-row" role="navigation" aria-label="Sections">
            {groups.map((g) => <a key={g.name} className="chip" href={`#${slug(g.name)}`}>{g.name}</a>)}
          </div>
          {groups.map((g) => (
            <div key={g.name} className="card" id={slug(g.name)}>
              <div className="card-head"><h3>{g.name}</h3>
                <span className="small">{g.links.map((l, i) => <span key={l.href}>{i ? " · " : ""}<Link href={l.href}>{l.label}</Link></span>)}</span></div>
              {g.findings.length > 0 && <ul className="small" style={{ marginTop: 0, paddingLeft: 18 }}>{g.findings.map((s, i) => <li key={i}>{s}</li>)}</ul>}
              <div style={{ overflowX: "auto" }}>
                <table className="summary-table small">
                  <thead><tr><th>Figure</th><th className="num">Latest</th><th>For</th><th className="num">Change</th><th className="num">On a year</th>
                    <th className="num">Rank</th><th>Recent</th><th>Source</th></tr></thead>
                  <tbody>{g.figures.map((f) => {
                    const r = g.ranks[f.id];
                    return (
                      <tr key={f.id}>
                        <td><Link href={`/economy/indicator/${f.id}`}>{f.label}</Link></td>
                        <td className="num" style={{ cursor: "pointer" }} onClick={() => open(f)} {...hover.bind(f.spark, f.label)}>
                          <button className="link" style={{ color: "inherit" }} onClick={(e) => { e.stopPropagation(); open(f); }} aria-label={`${f.label}: history`}>
                            <b>{formatValue(f.latest.value, f.unit, f.decimals ?? 1)}</b></button></td>
                        <td className={f.stale ? "warn" : "muted"}>{periodWords(f.latest.period)}</td>
                        <td className="num">{changeText(f)}</td>
                        <td className="num">{f.change_year != null ? changeText(f, f.change_year) : ""}</td>
                        <td className="num muted" title={r ? `Best is 1st, among ${d.peers}` : undefined}>{r ? `${r.rank} of ${r.of}` : ""}</td>
                        <td style={{ cursor: "pointer" }} onClick={() => open(f)}><Spark points={f.spark} /></td>
                        <td className="muted">{f.source}</td>
                      </tr>
                    );
                  })}</tbody>
                </table>
              </div>
            </div>
          ))}
          <RevisionsCard entity={d.entity} name={d.name} />
          {d.missing.length > 0 && <p className="caption">Not available for {d.name}: {d.missing.map((m) => m.label.toLowerCase()).join(", ")}.</p>}
        </>
      )}
      {hover.el}
    </Grid>
  );
}
