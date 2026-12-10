"use client";
// Change between two years, as bars either side of zero: every country's per cent (or number)
// change, rises in green and falls in red, with the other measure in grey beside each value.
// The world sits in its place with a shaded row, one country is picked out with a callout,
// and the four watched countries are always kept in the shortened list. Years can be
// projections (drawn as such in the caption). Choices live in the URL so a view can be shared.

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import AskButton from "@/components/AskButton";
import CountryChoice from "@/components/CountryChoice";
import PlacePicker, { type Place } from "@/components/PlacePicker";
import { addsUp } from "@/components/ShareCircle";
import { api, type ChangeRow, type Indicator, type IndicatorChange } from "@/lib/api";
import { compact, formatValue, SOURCE_LABEL } from "@/lib/format";
import { FIXED_ENTITY } from "@/lib/look";
import { KEY_COUNTRIES } from "@/lib/topics";

type Show = "ends" | "all";
type By = "pct" | "change";
type GroupKind = "none" | "continent" | "subregion" | "income_group" | "bloc";
const GROUP_KINDS: [GroupKind, string][] = [["none", "None"], ["continent", "Continents"], ["subregion", "Regions"],
  ["income_group", "Income groups"], ["bloc", "Blocs"]];
const SIZES: [number, string][] = [[0, "Any size"], [1e6, "1 million+"], [10e6, "10 million+"], [50e6, "50 million+"]];
const KEY = new Set(KEY_COUNTRIES.map((k) => k.id));

const sign = (v: number) => (v > 0 ? "+" : v < 0 ? "−" : "");
export const pctText = (v: number | null) => (v === null ? "–" : `${sign(v)}${Math.abs(v) < 10 && v !== 0 ? Math.abs(v).toFixed(1).replace(/\.0$/, "") : Math.round(Math.abs(v))}%`);
function amountText(v: number, unit: string, decimals: number): string {
  const a = Math.abs(v);
  const body = a >= 1e4 ? compact(a).replace(/M$/, "m").replace(/B$/, "bn") : formatValue(a, unit, decimals).replace(/ (people|persons)$/, "");
  return `${sign(v)}${body}`;
}
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
// " (mostly Jul)": the end month most countries are compared at.
function monthNote(rows: ChangeRow[]): string {
  const n: Record<string, number> = {};
  for (const r of rows) if (r.to_period) n[r.to_period.slice(5)] = (n[r.to_period.slice(5)] ?? 0) + 1;
  const top = Object.entries(n).sort((a, b) => b[1] - a[1])[0];
  return top ? ` (mostly ${MONTHS[+top[0] - 1]})` : "";
}

// Ticks for the axis: about five round steps across [lo, hi].
function ticks(lo: number, hi: number): number[] {
  const span = hi - lo || 1;
  const raw = span / 5, mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const out: number[] = [];
  for (let t = Math.ceil(lo / step) * step; t <= hi + 1e-9; t += step) out.push(+t.toPrecision(12));
  return out;
}

export default function ChangeBars({ indicator, start, end, highlight, onChange }: {
  indicator: Indicator; start?: number; end?: number; highlight: string;
  onChange: (p: { start?: number; end?: number; hl?: string }) => void;
}) {
  const ind = indicator;
  const [got, setGot] = useState<IndicatorChange | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [among, setAmong] = useState<Place[]>([]);
  const [size, setSize] = useState<number>(ind.indicator_id.startsWith("pop") ? 1e6 : 0);
  const [show, setShow] = useState<Show>("ends");
  const [each, setEach] = useState(12);
  const [by, setBy] = useState<By>(addsUp(ind) ? "pct" : "change");
  const [groupKind, setGroupKind] = useState<GroupKind>("none");
  const [q, setQ] = useState("");

  useEffect(() => {
    let live = true;
    setErr(null);
    api.indicatorChange(ind.indicator_id, { start, end, among: among.map((p) => p.id).join(",") || undefined, min_people: size || undefined,
      keep: size ? [...KEY, highlight].join(",") : undefined })
      .then((c) => live && setGot(c)).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [ind.indicator_id, start, end, among, size, highlight]);

  const val = (r: ChangeRow) => (by === "pct" ? r.pct ?? 0 : r.change);
  const sorted = useMemo(() => (got ? [...got.rows].sort((a, b) => val(b) - val(a)) : []), [got, by]); // eslint-disable-line react-hooks/exhaustive-deps

  // Which rows to draw: the ends of the list, plus the watched countries and the picked one, in order.
  const list = useMemo(() => {
    if (!got) return [] as ChangeRow[];
    let rows = sorted;
    if (q) rows = rows.filter((r) => r.name.toLowerCase().includes(q.toLowerCase()));
    else if (show === "ends" && rows.length > each * 2 + 6)
      rows = rows.filter((r, i) => i < each || i >= rows.length - each || KEY.has(r.entity_id) || r.entity_id === highlight);
    const extra = [...(got.world ? [got.world] : []),
      ...(groupKind === "none" ? [] : got.groups.filter((g) => g.type === groupKind
        || (groupKind === "bloc" && ["bloc", "alliance", "group"].includes(g.type))))];
    return [...rows, ...extra].sort((a, b) => val(b) - val(a));
  }, [got, sorted, show, each, q, highlight, groupKind, by]); // eslint-disable-line react-hooks/exhaustive-deps

  // Only years with figures (for monthly data, years with at least one month).
  const years = useMemo(() => {
    if (got?.years?.length) return got.years;
    const first = ind.first_year ?? 1950, last = got?.last_year ?? ind.last_year ?? new Date().getFullYear();
    return Array.from({ length: last - first + 1 }, (_, i) => first + i);
  }, [ind.first_year, ind.last_year, got?.last_year, got?.years]);

  if (err) return <section className="card"><h3>Change between two years</h3><p className="error small">{err}</p></section>;
  const vs = list.map(val);
  const lo = Math.min(0, ...vs), hi = Math.max(0, ...vs);
  const span = hi - lo || 1;
  // Room either side for the value labels: the plot runs from pad to 100 - pad.
  const padL = lo < 0 ? 16 : 2, padR = hi > 0 ? 20 : 4;
  const x = (v: number) => padL + ((v - lo) / span) * (100 - padL - padR);
  const zero = x(0);
  const fmtBy = (r: ChangeRow) => (by === "pct" ? pctText(r.pct) : amountText(r.change, ind.unit, ind.decimals));
  const fmtOther = (r: ChangeRow) => (by === "pct" ? amountText(r.change, ind.unit, ind.decimals) : pctText(r.pct));
  const pick = got?.rows.find((r) => r.entity_id === highlight);
  const w = got?.world;
  const n = got ? got.rows.length : 0;
  const projected = got && got.last_estimate_year && got.end && got.end > got.last_estimate_year;
  const sources = Array.from(new Set(list.map((r) => r.source_id))).map((s) => SOURCE_LABEL[s] ?? s);
  const title = `${ind.name}: change ${got?.start ?? ""} to ${got?.end ?? ""}`;
  const finding = got && w ? `World: ${pctText(w.pct)}, ${amountText(w.change, ind.unit, ind.decimals)}${/people|persons/.test(ind.unit) ? " people" : ""}. `
    + `${got.shrinking} of ${n} countries ${got.shrinking === 1 ? "falls" : "fall"}.` : "";

  return (
    <section className="card change-bars">
      <div className="card-head">
        <h3>Change between two years{got?.start ? `, ${got.start} to ${got.end}` : ""}</h3>
        <span className="card-actions">
          <AskButton title={title} indicator={ind.indicator_id} parts={() => [{
            key: "data", kind: "data", label: `${title} (${ind.unit})`,
            text: [`Country,${got?.start},${got?.end},Change,Per cent`, ...[...(got?.rows ?? []), ...(w ? [w] : [])].map((r) =>
              `"${r.name}",${+r.from.toPrecision(6)},${+r.to.toPrecision(6)},${+r.change.toPrecision(6)},${r.pct === null ? "" : r.pct.toFixed(2)}`)].join("\n"),
          }]} />
        </span>
      </div>
      <div className="row wrap small" style={{ gap: 10, alignItems: "center", marginBottom: 6 }}>
        <label>From{" "}
          <select value={got?.start ?? ""} onChange={(e) => onChange({ start: +e.target.value, end: got?.end ?? end })} aria-label="From year">
            {years.map((y) => <option key={y} value={y}>{y}{ind.last_estimate_year && y > ind.last_estimate_year ? " (projected)" : ""}</option>)}
          </select>
        </label>
        <label>to{" "}
          <select value={got?.end ?? ""} onChange={(e) => onChange({ start: got?.start ?? start, end: +e.target.value })} aria-label="To year">
            {years.map((y) => <option key={y} value={y}>{y}{ind.last_estimate_year && y > ind.last_estimate_year ? " (projected)" : ""}</option>)}
          </select>
        </label>
        <div className="seg small" role="group" aria-label="Bars show">
          <button className={by === "pct" ? "on" : ""} onClick={() => setBy("pct")}>Per cent</button>
          <button className={by === "change" ? "on" : ""} onClick={() => setBy("change")}>Number</button>
        </div>
        <CountryChoice value={highlight} onChange={(id) => onChange({ hl: id })} label="Pick out" />
      </div>
      <div className="row wrap small" style={{ gap: 10, alignItems: "center", marginBottom: 8 }}>
        <div className="seg small" role="group" aria-label="Which countries">
          <button className={show === "ends" && !q ? "on" : ""} onClick={() => { setShow("ends"); setQ(""); }}
            title="The biggest rises and falls, plus Australia, New Zealand, the UK, the US and the country picked out">Biggest rises and falls</button>
          <button className={show === "all" && !q ? "on" : ""} onClick={() => { setShow("all"); setQ(""); }}>All {n}</button>
        </div>
        {show === "ends" && !q && (
          <select value={each} onChange={(e) => setEach(+e.target.value)} aria-label="How many each way">
            {[5, 8, 12, 20, 30].map((k) => <option key={k} value={k}>{k} each way</option>)}
          </select>
        )}
        <select value={size} onChange={(e) => setSize(+e.target.value)} aria-label="Country size" title="Leave out countries with fewer people in the first year (Australia, New Zealand, the UK, the US and the country picked out always stay)">
          {SIZES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <label>Group rows{" "}
          <select value={groupKind} onChange={(e) => setGroupKind(e.target.value as GroupKind)} aria-label="Group rows">
            {GROUP_KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </select>
        </label>
        <input type="search" placeholder="Find a country" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: 150 }} />
      </div>
      <div className="small" style={{ marginBottom: 8, maxWidth: 420 }}>
        <PlacePicker value={among} onChange={setAmong} placeholder="Among all countries (type a group or country)" />
      </div>
      {!got ? <p className="muted small">Loading…</p> : list.length === 0 ? <p className="small">
          No country has figures for both {got.start} and {got.end}
          {years.length ? <> (figures run {years[0]} to {years[years.length - 1]})</> : null}.
          {got.suggest && <> <button className="link" onClick={() => onChange({ start: got.suggest!.start, end: got.suggest!.end })}>
            Use {got.suggest.start} to {got.suggest.end} instead</button> ({got.suggest.countries} {got.suggest.countries === 1 ? "country" : "countries"}).</>}
        </p> : (
        <>
          {finding && <p className="finding">{finding}</p>}
          <div className="cb-plot">
            <div className="cb-row cb-axis" aria-hidden>
              <span />
              <div className="cb-track">
                <span className="cb-dir down" style={{ right: `${100 - zero}%` }}>{lo < 0 ? "← falling" : ""}</span>
                <span className="cb-dir up" style={{ left: `${zero}%` }}>{hi > 0 ? "rising →" : ""}</span>
                {ticks(lo, hi).map((t) => (
                  <span key={t} className="cb-tick" style={{ left: `${x(t)}%` }}>{by === "pct" ? `${t > 0 ? "+" : t < 0 ? "−" : ""}${Math.abs(t)}%` : amountText(t, ind.unit, ind.decimals)}</span>
                ))}
              </div>
            </div>
            {list.map((r) => {
              const v = val(r), isW = r.type === "world", isGroup = r.type !== "country" && !isW, isPick = r.entity_id === highlight;
              const left = Math.min(x(v), zero), width = Math.abs(x(v) - zero);
              const fixed = FIXED_ENTITY[r.entity_id];
              const fill = isPick ? (fixed ? `var(${fixed})` : "var(--cb-pick)") : isW ? "var(--ink)" : v >= 0 ? "var(--good)" : "var(--bad)";
              return (
                <div key={r.entity_id} className={`cb-row${isW ? " world" : ""}${isPick ? " pick" : ""}${isGroup ? " group" : ""}`}
                  title={`${r.name}: ${formatValue(r.from, ind.unit, ind.decimals)} in ${got.freq && got.freq !== "A" && r.from_period ? r.from_period : got.start}, ${formatValue(r.to, ind.unit, ind.decimals)} in ${got.freq && got.freq !== "A" && r.to_period ? r.to_period : got.end}${r.projected ? " (projected)" : ""}`}>
                  <span className="cb-name" style={isPick ? { color: fill } : fixed && !isW ? { color: `var(${fixed})`, fontWeight: 600 } : undefined}>
                    {isW || isGroup ? r.name : <Link href={`/entity/${r.entity_id}`}>{r.name}</Link>}
                  </span>
                  <div className="cb-track">
                    {ticks(lo, hi).map((t) => <i key={t} className={t === 0 ? "cb-grid zero" : "cb-grid"} style={{ left: `${x(t)}%` }} />)}
                    <i className="cb-bar" style={{ left: `${left}%`, width: `${Math.max(width, 0.3)}%`, background: fill }} />
                    {isPick ? (
                      <span className="cb-callout" style={v >= 0 ? { left: `${x(v)}%`, background: fill } : { right: `${100 - x(v)}%`, background: fill }}>
                        {pctText(r.pct)} · {amountText(r.change, ind.unit, ind.decimals)}{/people|persons/.test(ind.unit) ? " people" : ""}
                      </span>
                    ) : (
                      <span className={`cb-label ${v >= 0 ? "up" : "down"}`} style={v >= 0 ? { left: `${x(v)}%` } : { right: `${100 - x(v)}%` }}>
                        {v >= 0 ? <><b>{fmtBy(r)}</b> <em>{fmtOther(r)}</em></> : <><em>{fmtOther(r)}</em> <b>{fmtBy(r)}</b></>}
                      </span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
          <p className="caption">
            Bar = {by === "pct" ? "per cent change" : `change in ${ind.unit}`}, {got.start} to {got.end}; grey = {by === "pct" ? "change in number" : "per cent change"}.
            {projected ? ` Years after ${got.last_estimate_year} are projections.` : ""}
            {got.freq && got.freq !== "A" ? ` ${got.freq === "Q" ? "Quarterly" : "Monthly"} figures: each country's latest ${got.freq === "Q" ? "quarter" : "month"} in ${got.end}${monthNote(list)} against the same ${got.freq === "Q" ? "quarter" : "month"} in ${got.start} (or its latest there).` : ""}
            {show === "ends" && !q && n > each * 2 + 6 ? ` Showing the ${each} biggest rises and falls of ${n} countries, plus Australia, New Zealand, the UK and the US.` : ""}
            {pick ? "" : ` ${highlight} has no figures for both years.`}
            {sources.length ? ` Source: ${sources.join("; ")}.` : ""}
          </p>
        </>
      )}
    </section>
  );
}
