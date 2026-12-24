"use client";

// The charts of one part of a country's page: small ones, many to a row, each with its newest figure. Pressing one opens
// it above them at full size, with everything a chart can do; "Full size" shows them all that way.
import { useEffect, useRef, useState, type ReactNode } from "react";
import ChartCard from "@/components/ChartCard";
import CountryChoice from "@/components/CountryChoice";
import Grid, { CardGuard } from "@/components/Grid";
import { api, type EventRow, type Indicator, type SeriesRow } from "@/lib/api";
import type { Named } from "@/lib/charts";
import { valueText } from "@/lib/format";
import { useEntityNames } from "@/lib/flags";
import { sparkPath } from "@/lib/look";
import type { Term } from "@/lib/parties";
import { periodWords, px } from "@/lib/period";

type Props = {
  entity: string; charts: Indicator[];
  open: Indicator | null; onOpen: (indicator: string | null) => void; full: boolean;
  lines: (i: Indicator) => Named[]; // the place, and the average beside it where one is chosen
  kind: (id: string) => "line" | "bar" | undefined; events: EventRow[]; terms: Term[];
  options: ReactNode; // events, projected years, governing party, a group's average
};

function Small({ i, entity, on, onOpen }: { i: Indicator; entity: string; on: boolean; onOpen: () => void }) {
  const [rows, setRows] = useState<SeriesRow[] | null>(null);
  useEffect(() => {
    let live = true;
    setRows(null);
    api.series(i.indicator_id, [entity]).then((r) => live && setRows(r.filter((x) => x.status !== "P"))).catch(() => live && setRows([]));
    return () => { live = false; };
  }, [i.indicator_id, entity]);
  if (rows && !rows.length) return null; // no figures here for this place
  const last = rows?.[rows.length - 1], first = rows?.[0];
  return (
    <button className={`mini-chart${on ? " on" : ""}`} aria-pressed={on} onClick={onOpen} title={on ? "Close the large chart" : `${i.name}: open it large`}>
      <span className="mini-name">{i.name}</span>
      <span className="mini-value"><b>{last ? valueText(last.value, i.unit, i.decimals) : "…"}</b>{last && <span className={px(last.period) < new Date().getFullYear() - 3 ? "old" : ""}>{periodWords(last.period)}</span>}</span>
      <svg viewBox="0 0 100 30" preserveAspectRatio="none" aria-hidden>{rows && <path d={sparkPath(rows.map((r) => [px(r.period), r.value]), 100, 30, 1)} />}</svg>
      <span className="mini-years"><span>{first && Math.floor(px(first.period))}</span><span>{last && Math.floor(px(last.period))}</span></span>
    </button>
  );
}

export default function SectionCharts({ entity, charts, open, onOpen, full, lines, kind, events, terms, options }: Props) {
  const name = useEntityNames();
  const [added, setAdded] = useState<string[]>([]);
  const [adding, setAdding] = useState(false);
  const top = useRef<HTMLDivElement>(null);
  useEffect(() => { setAdded([]); setAdding(false); }, [entity]);
  // Opened from a small chart further down, or from a figure on the Overview: bring the large one into sight.
  useEffect(() => {
    const at = open && top.current?.getBoundingClientRect();
    if (at && (at.top < 60 || at.top > window.innerHeight * 0.6)) top.current!.scrollIntoView({ block: "start" });
  }, [open?.indicator_id]); // eslint-disable-line react-hooks/exhaustive-deps
  const big = (i: Indicator, more: Named[] = []) => {
    const who = [...lines(i), ...more];
    return <ChartCard key={i.indicator_id} indicator={i} entities={who} kind={who.length > 1 ? "line" : kind(i.indicator_id)} events={events} parties={who.length > 1 ? [] : terms} hideEmpty={full} height={full ? undefined : 280} />;
  };
  if (!charts.length && !open) return null;
  return (
    <div className="section-charts">
      {(full || open) && options}
      {open && (
        <div className="mini-open" ref={top}>
          <div className="mini-tools small">
            {adding ? <CountryChoice value="" label="Beside it" placeholder="Type a country" onChange={(id) => { if (id !== entity && !added.includes(id)) setAdded([...added, id].slice(-5)); setAdding(false); }} />
              : added.length < 5 && <button className="link" onClick={() => setAdding(true)}>Add a country</button>}
            {added.map((id) => <button key={id} className="chip" onClick={() => setAdded(added.filter((x) => x !== id))} title={`Take ${name(id)} off the chart`}>{name(id)} ×</button>)}
            <button className="link" onClick={() => onOpen(null)}>Close</button>
          </div>
          <CardGuard>{big(open, added.map((id) => ({ id, name: name(id) })))}</CardGuard>
        </div>
      )}
      {full ? <Grid className="two">{charts.filter((i) => i !== open).map((i) => big(i))}</Grid>
        : charts.length > 0 && <div className="mini-charts">{charts.map((i) => <Small key={i.indicator_id} i={i} entity={entity} on={open?.indicator_id === i.indicator_id} onOpen={() => onOpen(open?.indicator_id === i.indicator_id ? null : i.indicator_id)} />)}</div>}
    </div>
  );
}
