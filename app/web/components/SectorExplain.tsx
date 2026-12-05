"use client";

// The plain-words parts of a sector page (contract sector_explain.yaml): Start here, everyday
// comparisons, words with their meaning on hover, what's in the price, the sectors it needs and
// feeds, "what if" cards, and jobs and emissions.

import Link from "next/link";
import { Fragment, type ReactNode } from "react";
import type { SectorExplain as Explain, SectorLink } from "@/lib/api";

type Terms = Explain["terms"];

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

// Text with each known word (first time it appears on the card) underlined, its meaning on hover or focus.
export function WithTerms({ text, terms, used }: { text: string; terms: Terms; used?: Set<string> }) {
  if (!terms.length) return <>{text}</>;
  const sorted = [...terms].sort((a, b) => b.term.length - a.term.length);
  const re = new RegExp(`(?<![\\w-])(${sorted.map((t) => escape(t.term)).join("|")})(?![\\w-])`, "gi");
  const seen = used ?? new Set<string>();
  const out: ReactNode[] = [];
  let last = 0;
  for (const m of text.matchAll(re)) {
    const t = sorted.find((x) => x.term.toLowerCase() === m[0].toLowerCase());
    if (!t || seen.has(t.term.toLowerCase())) continue;
    seen.add(t.term.toLowerCase());
    out.push(text.slice(last, m.index));
    out.push(<span key={m.index} className="term" tabIndex={0}>{m[0]}<span className="term-tip" role="tooltip">{t.text}</span></span>);
    last = (m.index ?? 0) + m[0].length;
  }
  out.push(text.slice(last));
  return <>{out.map((x, i) => <Fragment key={i}>{x}</Fragment>)}</>;
}

export function StartHere({ e, name }: { e: Explain; name: string }) {
  const used = new Set<string>();
  const cell = (label: string, text: string) => (
    <div><b>{label}</b><WithTerms text={text} terms={e.terms} used={used} /></div>
  );
  return (
    <div className="card sx-start" id="start">
      <h3>Start here: {name}</h3>
      <div className="sx-start-grid">
        {cell("What it is", e.what)}
        {cell("Why it matters", e.why)}
        {cell("Who controls it", e.who)}
        {cell("New Zealand", e.nz)}
      </div>
      {e.scale?.length ? <div className="sx-scale">{e.scale.map((s) => <span key={s}>{s}</span>)}</div> : null}
      {e.jobs || e.emissions ? (
        <div className="sx-start-grid two small">
          {e.jobs ? <div><b>Jobs</b><WithTerms text={e.jobs} terms={e.terms} used={used} /></div> : null}
          {e.emissions ? <div><b>Emissions</b><WithTerms text={e.emissions} terms={e.terms} used={used} /></div> : null}
        </div>
      ) : null}
      {e.terms.length ? (
        <details className="sx-words small">
          <summary>Words used on this page ({e.terms.length})</summary>
          <dl>{e.terms.map((t) => <Fragment key={t.term}><dt>{t.term}</dt><dd>{t.text}</dd></Fragment>)}</dl>
          <Link href="/glossary#sectors">Every word in the glossary</Link>
        </details>
      ) : null}
      <p className="caption">Underlined words explain themselves when you point at them. Rough, rounded figures, written by hand.</p>
    </div>
  );
}

const PART_COLOURS = ["var(--r1, #2a78d6)", "var(--r4, #6250d6)", "var(--r3, #eb6834)", "var(--r2, #1baf7a)", "#b08a2e", "var(--muted)"];

export function PriceParts({ p, terms }: { p: NonNullable<Explain["price"]>; terms: Terms }) {
  const col = (i: number) => (i === p.parts.length - 1 && /left|profit/i.test(p.parts[i].name) ? "var(--muted)" : PART_COLOURS[i % (PART_COLOURS.length - 1)]);
  return (
    <div className="card" id="price">
      <h3>{p.title} {p.total ? <span className="muted small">· {p.total}</span> : null}</h3>
      <div className="sx-stack" role="img" aria-label={p.parts.map((x) => `${x.name} ${x.share}%`).join(", ")}>
        {p.parts.map((x, i) => <i key={x.name} style={{ width: `${x.share}%`, background: col(i) }} title={`${x.name}: ${x.share}%`}>{x.share >= 9 ? `${x.share}%` : ""}</i>)}
      </div>
      <div className="sx-legend small">
        {p.parts.map((x, i) => <Fragment key={x.name}><s style={{ background: col(i) }} /><span><WithTerms text={x.name} terms={terms} /></span><b>{x.value ?? `${x.share}%`}</b></Fragment>)}
      </div>
      {p.note ? <p className="small" style={{ marginBottom: 0 }}><WithTerms text={p.note} terms={terms} /></p> : null}
      {p.source ? <p className="caption">{p.source}</p> : null}
    </div>
  );
}

function LinkBox({ x }: { x: SectorLink }) {
  const body = <>{x.name}{x.note ? <small>{x.note}</small> : null}</>;
  return x.sector ? <Link className="sx-node" href={`/sectors/${x.sector}`} title={`Open ${x.sector_name}`}>{body}<em>{x.sector_name} →</em></Link>
    : <span className="sx-node">{body}</span>;
}

export function Connected({ e, name }: { e: Explain; name: string }) {
  if (!e.needs.length && !e.into.length) return null;
  return (
    <div className="card" id="connected">
      <h3>Connected sectors</h3>
      <div className="sx-web">
        <div><span className="caption">{name} needs</span>{e.needs.map((x) => <LinkBox key={x.name} x={x} />)}</div>
        <div className="sx-me">{name}</div>
        <div><span className="caption">{name} goes into</span>{e.into.map((x) => <LinkBox key={x.name} x={x} />)}</div>
      </div>
      <p className="caption">Click a box with an arrow to follow the chain to that sector.</p>
    </div>
  );
}

const LEVEL = { low: "Small", med: "Medium", high: "Big" } as const;

export function WhatIf({ e }: { e: Explain }) {
  if (!e.whatif.length) return null;
  return (
    <div className="card" id="whatif">
      <h3>What if…</h3>
      <div className="sx-whatif">
        {e.whatif.map((w) => (
          <div key={w.title}>
            <h4>{w.title} <span className={`sx-level ${w.level}`}>{LEVEL[w.level]} effect</span></h4>
            <p className="small"><WithTerms text={w.text} terms={e.terms} /></p>
            {w.links.length ? <p className="small">See: {w.links.map((l, i) => <Fragment key={l.sector}>{i ? ", " : ""}<Link href={`/sectors/${l.sector}`}>{l.name}</Link></Fragment>)}</p> : null}
          </div>
        ))}
      </div>
      <p className="caption">Written by hand: rough effects and how big they might be, not forecasts.</p>
    </div>
  );
}
