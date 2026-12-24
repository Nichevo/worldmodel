"use client";

// "Where this number came from": for one figure (place, indicator, year) the source shown first, its series
// code, the release and when it was fetched, the steps applied (scaling, group sums, projections, our
// estimates), and every other source's value for the same year. Any page opens it with openSource({...});
// SourceHost (mounted once in the layout) shows it.

import Link from "next/link";
import { useEffect, useState } from "react";
import { analysis, type Provenance, type SourceRow } from "@/lib/analysis";
import { formatValue, dayText } from "@/lib/format";

export type SourceAsk = { entity: string; indicator: string; year: number; freq?: string };
const EVENT = "wm-source";

export function openSource(ask: SourceAsk) {
  if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent<SourceAsk>(EVENT, { detail: ask }));
}

// A small ⓘ that opens the card, for tiles and table cells.
export function SourceButton({ entity, indicator, year }: { entity: string; indicator: string; year: number | null | undefined }) {
  if (!year) return null;
  return (
    <button type="button" className="source-i" title="Where this number came from" aria-label="Where this number came from"
      onClick={(e) => { e.preventDefault(); e.stopPropagation(); openSource({ entity, indicator, year }); }}>ⓘ</button>
  );
}

function day(iso: string | null | undefined) {
  return iso ? dayText(iso) : "–";
}

function Row({ r, p, first }: { r: SourceRow; p: Provenance; first: boolean }) {
  return (
    <div className={`pv-row${first ? " first" : ""}`}>
      <div>
        <b>{r.url ? <a href={r.url} target="_blank" rel="noreferrer">{r.source_name}</a> : r.source_name}</b>
        {r.publisher && r.publisher !== r.source_name ? <span className="muted"> · {r.publisher}</span> : null}
        {r.value !== null && r.value !== undefined && <span className="pv-val">{formatValue(r.value, p.unit, p.decimals ?? 1)}</span>}
      </div>
      <div className="small ink-2">
        {r.series ? <>Series <code>{r.series}</code> · </> : null}
        {r.vintage ? <>release {r.release ?? r.vintage} · </> : null}
        fetched {day(r.fetched)}
        {r.status === "P" ? <> · <b>the source&apos;s projection</b></> : null}
        {r.licence ? <> · {r.licence}</> : null}
      </div>
      {r.steps.length > 0 && <ul className="small">{r.steps.map((s) => <li key={s}>{s}</li>)}</ul>}
      {r.notes && <div className="small muted">{r.notes}</div>}
    </div>
  );
}

export default function SourceHost() {
  const [ask, setAsk] = useState<SourceAsk | null>(null);
  const [got, setGot] = useState<Provenance | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const on = (e: Event) => setAsk((e as CustomEvent<SourceAsk>).detail);
    window.addEventListener(EVENT, on);
    return () => window.removeEventListener(EVENT, on);
  }, []);
  useEffect(() => {
    if (!ask) return;
    setGot(null);
    setError(null);
    analysis.source(ask.entity, ask.indicator, ask.year, ask.freq).then(setGot).catch((e) => setError(String(e.message || e)));
  }, [ask]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => e.key === "Escape" && setAsk(null);
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  if (!ask) return null;
  return (
    <div className="find-big-back" onClick={() => setAsk(null)}>
      <div className="find-big card source-card" role="dialog" aria-modal="true" style={{ maxWidth: 620 }} aria-label="Where this number came from" onClick={(e) => e.stopPropagation()}>
        <button className="link close" onClick={() => setAsk(null)} aria-label="Close" style={{ float: "right" }}>×</button>
        <h3 style={{ marginTop: 0 }}>Where this number came from</h3>
        {error && <p className="error">{error}</p>}
        {!got && !error && <p className="muted">Looking…</p>}
        {got && <>
          <p><b>{got.indicator_name}</b>, {got.name}, {got.year}{got.unit ? <span className="muted"> ({got.unit})</span> : null}</p>
          {got.shown ? <Row r={got.shown} p={got} first /> : <p className="muted">No value stored for that year.</p>}
          {got.estimate && (
            <p className="small">Our estimate: {got.estimate.method}
              {got.estimate.from_year ? ` from ${got.estimate.from_year}${got.estimate.to_year ? `–${got.estimate.to_year}` : ""}` : ""}
              {got.estimate.other_source ? `, using ${got.estimate.other_source}` : ""}.</p>
          )}
          {got.others.length > 0 && <>
            <h4>Other sources for the same year</h4>
            {got.others.map((r) => <Row key={r.source_id + (r.series ?? "")} r={r} p={got} first={false} />)}
          </>}
          <p className="caption">
            The first-ranked source with a value is shown; the order is in the indicator&apos;s list of sources.
            {got.built_at ? ` Built ${day(got.built_at)}.` : ""} <Link href={`/indicator/${got.indicator_id}?e=${got.entity}`} onClick={() => setAsk(null)}>The indicator page</Link>
            {" · "}<Link href="/data?tab=sources" onClick={() => setAsk(null)}>Every source</Link>
          </p>
        </>}
      </div>
    </div>
  );
}
