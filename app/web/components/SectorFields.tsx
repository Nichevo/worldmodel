"use client";

// Big oil and gas fields: the Sectors > Fields tab (how long fields take from discovery to first
// output, how fast they run down after their peak, New Zealand's official outlook, then every
// named field with filters), the oil and gas sector pages' "Biggest fields" card, the steel and
// cement pages' "Biggest plants" card, and a country's "Oil and gas fields" card.
import type * as echarts from "echarts";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import CardAsk from "@/components/CardAsk";
import EChart from "@/components/EChart";
import Help from "@/components/Help";
import { get } from "@/lib/api";
import { openAsk } from "@/lib/ai";
import { cssVar } from "@/lib/colors";
import { boe, capacity, FIELD_KINDS, FIELD_STATUS_WORDS, fieldKindColour, fieldKindName, mboe, steelRouteColour, steelRouteName } from "@/lib/fields";

export type FieldRow = {
  id: string; name: string; country: string | null; country_name: string | null; kind: string | null; kind_name: string | null;
  status: string | null; setting: string | null; operator: string | null; owners: string | null; found: number | null; fid: number | null;
  first: number | null; shut: number | null; oil_kbd: number | null; gas_mcmd: number | null; boe_kbd: number | null; year: number | null;
  forecast: boolean; reserves_mboe: number | null; reserves_year: number | null; years_left: number | null; rank: number | null;
  series: [number, number][]; outlook: [number, number][]; basin: boolean; note: string | null; found_by: string | null;
  wiki: string | null; page: string | null; lon: number; lat: number; stale: boolean;
  oil_country?: number; gas_country?: number; oil_world?: number; gas_world?: number;
};
type FieldList = { total: number; rows: FieldRow[]; counts: Record<string, number>; countries: { entity_id: string; name: string }[]; stored: number; sources: string[] };
type LeadGroup = { n: number; to_first: number | null; to_fid: number | null; fid_to_first: number | null; n_fid: number; q1: number | null; q3: number | null };
type FieldLead = {
  all: LeadGroup | null; by_setting: (LeadGroup & { setting: string; name: string })[]; by_decade: (LeadGroup & { decade: number })[];
  by_kind: (LeadGroup & { kind: string; name: string })[]; examples: (FieldRow & { to_first: number })[]; waiting: (FieldRow & { waiting_so_far: number })[];
};
type Decline = { fields: number; middle: [number, number, number][]; drop_per_year: number | null; peak_min: number;
  biggest?: { name: string; country_name: string; peak: number; peak_year: number; points: [number, number][] }[] };
type Outlook = { country: string; country_name: string; fields: { name: string; kind: string; points: [number, number][] }[]; total: [number, number][] };
type PlantRow = { id: string; name: string; country: string | null; country_name: string | null; status: string | null; route: string | null;
  capacity: number | null; iron?: number | null; clinker?: number | null; owners: string | null; opened: number | null; wiki: string | null; lat: number; lon: number };
export type PlantList = { name: string; unit: string; total: number; stored: number; rows: PlantRow[];
  routes: Record<string, number>; by_country: { entity_id: string; name: string; capacity: number }[] };
export type SectorExtraction = ({ kind: "fields"; sector: string; fields: FieldRow[]; total: number; stored: number; lead?: FieldLead["by_setting"];
  all?: LeadGroup | null; decline?: Decline }) | ({ kind: "plants"; sector: string; plant: "steel" | "cement" } & PlantList);
type CountryFields = { country: string; fields: FieldRow[]; total: number; covered?: { oil: number | null; gas: number | null };
  outlook: Outlook | null; plants: Record<string, { count: number; capacity: number; unit: string; top: PlantRow[] }> };

const mapHref = (r: { lon: number; lat: number }, layer = "big_fields") => `/?at=${r.lon},${r.lat},8&show=${layer}`;
const PAGE = 100;
const pct = (v?: number) => (typeof v === "number" ? `${v < 0.1 ? "<0.1" : v.toFixed(v < 10 ? 1 : 0)}%` : null);

function Spark({ s, colour }: { s: [number, number][]; colour: string }) {
  if (s.length < 3) return null;
  const top = Math.max(...s.map(([, v]) => v));
  const w = 70, h = 18;
  const pts = s.map(([, v], i) => `${(i / (s.length - 1)) * w},${h - (v / (top || 1)) * (h - 2) - 1}`).join(" ");
  return <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-label={`Output ${s[0][0]} to ${s[s.length - 1][0]}`} role="img">
    <polyline points={pts} fill="none" stroke={colour} strokeWidth={1.4} /></svg>;
}

export function FieldTable({ rows, showKind = true }: { rows: FieldRow[]; showKind?: boolean }) {
  return (
    <div className="table-scroll">
      <table className="small mine-table">
        <thead><tr><th>Field</th>{showKind ? <th>Oil or gas</th> : null}<th>Country</th><th className="num">Output</th><th>Share</th>
          <th className="num">Reserves left</th><th>Run by</th><th className="num">Found</th><th className="num">First output</th><th>Since 2000</th><th /></tr></thead>
        <tbody>
          {rows.map((r) => {
            const share = [pct(r.oil_country) && `${pct(r.oil_country)} of its oil`, pct(r.gas_country) && `${pct(r.gas_country)} of its gas`].filter(Boolean).join(", ");
            return (
              <tr key={r.id} className={r.country === "NZL" ? "selected" : ""}>
                <td title={r.note ?? undefined}>{r.page || r.wiki ? <a href={(r.page ?? r.wiki)!} target="_blank" rel="noreferrer">{r.name}</a> : r.name}
                  {r.basin ? <span className="muted" title="A whole basin or play, counted as one"> · basin</span> : null}
                  {r.status && r.status !== "producing" ? <span className="muted"> · {(FIELD_STATUS_WORDS[r.status] ?? r.status).toLowerCase()}</span> : null}</td>
                {showKind ? <td><i className="dot-sw" style={{ background: fieldKindColour(r.kind) }} />{fieldKindName(r.kind)}</td> : null}
                <td>{r.country_name ?? "–"}</td>
                <td className="num" title="Oil and gas together, as barrels of oil equivalent a day">{r.boe_kbd !== null ? <>{boe(r.boe_kbd)}<span className="muted"> {r.year}{r.forecast ? " (exp.)" : ""}</span></> : "–"}
                  {r.stale ? <span className="muted" title="The newest figure any list gives is over three years old"> *</span> : null}</td>
                <td>{share || "–"}</td>
                <td className="num">{r.reserves_mboe !== null ? mboe(r.reserves_mboe) : "–"}{r.years_left ? <span className="muted"> ({r.years_left} yrs)</span> : null}</td>
                <td>{r.operator ?? r.owners ?? "–"}</td>
                <td className="num">{r.found ?? "–"}</td>
                <td className="num">{r.first ?? "–"}{r.shut ? <span className="muted"> (shut {r.shut})</span> : null}</td>
                <td><Spark s={r.series} colour={fieldKindColour(r.kind)} /></td>
                <td><Link href={mapHref(r)} title="Show it on the map">Map</Link></td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** Years from discovery to the go-ahead and from the go-ahead to first output, by setting. */
function LeadBars({ rows }: { rows: (LeadGroup & { name: string })[] }) {
  const max = Math.max(12, ...rows.map((r) => r.to_first ?? 0));
  return (
    <div className="mine-lead">
      {rows.map((r) => {
        const a = r.to_fid !== null && r.fid_to_first !== null ? r.to_fid : null;
        const b = a !== null ? r.fid_to_first : null;
        return (
          <div key={r.name} className="mine-lead-row">
            <span className="mine-lead-name">{r.name} <span className="muted small">({r.n})</span></span>
            <div className="mine-lead-bar" style={{ width: `${(100 * (r.to_first ?? 0)) / max}%` }}
              title={`${r.n} fields. Discovery to first output: middle ${r.to_first} years${r.q1 !== null ? ` (half between ${r.q1} and ${r.q3})` : ""}`
                + `${a !== null ? `\nDiscovery to go-ahead: ${a}; go-ahead to first output: ${b} (${r.n_fid} fields with a go-ahead year)` : ""}`}>
              {a !== null && b !== null && a + b > 0
                ? <><span className="mine-part-a" style={{ width: `${(100 * a) / (a + b)}%` }} /><span className="mine-part-c" style={{ width: `${(100 * b) / (a + b)}%` }} /></>
                : <span className="mine-part-b" style={{ width: "100%" }} />}
            </div>
            <b className="mine-lead-n">{r.to_first ?? "–"}</b>
          </div>
        );
      })}
      <div className="mine-lead-key small muted">
        <span><i className="mine-part-a" />Discovery to go-ahead (FID)</span><span><i className="mine-part-c" />Building, to first output</span>
        <span><i className="mine-part-b" />No go-ahead year known</span><span>middle field, years</span>
      </div>
    </div>
  );
}

function DeclineChart({ d, height = 220 }: { d: Decline; height?: number }) {
  const option = useCallback((): echarts.EChartsOption => {
    const ink = cssVar("--ink-2"), grid = cssVar("--border");
    const lines: echarts.SeriesOption[] = (d.biggest ?? []).map((c) => ({ type: "line", name: `${c.name} (${c.country_name}, peak ${Math.round(c.peak)} kboe/d in ${c.peak_year})`,
      data: c.points, showSymbol: false, lineStyle: { width: 1, opacity: 0.35 }, color: cssVar("--ink-3"), silent: false }));
    return {
      animation: false, grid: { left: 40, right: 12, top: 10, bottom: 32 },
      tooltip: { trigger: "item", formatter: (p) => { const q = p as unknown as { seriesName: string; value: [number, number] }; return `${q.seriesName}<br/>${q.value[0]} years after: ${q.value[1]}% of peak`; } },
      xAxis: { type: "value", name: "Years after its peak", nameLocation: "middle", nameGap: 20, nameTextStyle: { color: ink, fontSize: 10 }, max: 25,
        axisLabel: { color: ink, fontSize: 10 }, axisLine: { lineStyle: { color: grid } }, splitLine: { show: false } },
      yAxis: { type: "value", max: 100, axisLabel: { color: ink, fontSize: 10, formatter: "{value}%" }, splitLine: { lineStyle: { color: grid, opacity: 0.5 } } },
      series: [...lines, { type: "line", name: "Middle field", data: d.middle.map(([t, v]) => [t, v]), showSymbol: false, lineStyle: { width: 3 },
        color: cssVar("--series-1"), endLabel: { show: true, formatter: "middle field", color: ink, fontSize: 10 } }],
    };
  }, [d]);
  return <EChart option={option} height={height} label="Output as a share of each field's peak, by years since the peak" />;
}

function OutlookChart({ o, height = 200 }: { o: Outlook; height?: number }) {
  const option = useCallback((): echarts.EChartsOption => {
    const ink = cssVar("--ink-2"), grid = cssVar("--border");
    const years = o.total.map(([y]) => y);
    const top = o.fields.slice(0, 7), rest = o.fields.slice(7);
    const val = (f: Outlook["fields"][number], y: number) => f.points.find((p) => p[0] === y)?.[1] ?? 0;
    const series: echarts.SeriesOption[] = top.map((f, i) => ({ type: "bar", stack: "a", name: f.name, data: years.map((y) => val(f, y)),
      color: cssVar(`--series-${(i % 8) + 1}`), barMaxWidth: 22 }));
    if (rest.length) series.push({ type: "bar", stack: "a", name: "Others", data: years.map((y) => rest.reduce((s, f) => s + val(f, y), 0)), color: cssVar("--ink-3"), barMaxWidth: 22 });
    return {
      animation: false, grid: { left: 40, right: 8, top: 34, bottom: 22 }, legend: { top: 0, textStyle: { color: ink, fontSize: 10 }, itemHeight: 6, type: "scroll" },
      tooltip: { trigger: "axis", valueFormatter: (v) => (typeof v === "number" ? boe(v) : "–") },
      xAxis: { type: "category", data: years.map(String), axisLabel: { color: ink, fontSize: 10 }, axisLine: { lineStyle: { color: grid } } },
      yAxis: { type: "value", axisLabel: { color: ink, fontSize: 10 }, splitLine: { lineStyle: { color: grid, opacity: 0.5 } } }, series,
    };
  }, [o]);
  return <EChart option={option} height={height} label={`${o.country_name}: expected oil and gas output by field, thousand boe a day`} />;
}

export function FieldLeadTimes() {
  const [d, setD] = useState<FieldLead | null>(null);
  const [dec, setDec] = useState<Decline | null>(null);
  const [nz, setNz] = useState<Outlook | null>(null);
  useEffect(() => {
    get<FieldLead>("/sectors/field-lead-times").then(setD).catch(() => setD(null));
    get<Decline>("/sectors/field-decline").then(setDec).catch(() => setDec(null));
    get<Outlook>("/sectors/field-outlook/NZL").then((o) => setNz(o.fields.length ? o : null)).catch(() => setNz(null));
  }, []);
  if (!d?.all && !dec?.fields && !nz) return null;
  const ask = () => openAsk({ title: "How long oil and gas fields take, and how fast they run down", page: "/sectors?tab=fields",
    parts: [{ key: "data", kind: "data", label: "Lead times and run-down", text: [
      ...(d?.by_setting ?? []).map((r) => `${r.name}: ${r.to_first} years from discovery to first output (${r.n} fields)`),
      ...(d?.by_decade ?? []).map((r) => `Found in the ${r.decade}s: ${r.to_first} years`),
      dec?.drop_per_year ? `After the peak, output falls about ${dec.drop_per_year}% a year (middle of ${dec.fields} fields)` : "",
      ...(nz?.total ?? []).map(([y, v]) => `NZ expected ${y}: ${Math.round(v)} kboe/d`)].filter(Boolean).join("\n") }] });
  return (
    <>
      {d?.all ? (
        <div className="card" style={{ gridColumn: "1 / -1" }}>
          <div className="card-head"><h3>How long a new field takes <Help note="sectors_fields" /></h3><CardAsk onAsk={ask} /></div>
          <p className="ink-2" style={{ marginTop: 0 }}>The middle field on the map took <b>{d.all.to_first} years</b> from discovery to first output
            {d.all.to_fid !== null ? <>, about {d.all.to_fid} of them before the go-ahead (final investment decision)</> : null} ({d.all.n} fields with both years).</p>
          <LeadBars rows={d.by_setting} />
          <div className="mine-lead-more">
            {d.by_decade.length ? <div><h4>By decade found</h4><table className="small"><tbody>
              {d.by_decade.map((r) => <tr key={r.decade}><td>{r.decade}s <span className="muted">({r.n})</span></td><td className="num"><b>{r.to_first}</b> years</td></tr>)}
            </tbody></table></div> : null}
            <div><h4>Big ones</h4><table className="small"><tbody>
              {d.examples.slice(0, 10).map((r) => <tr key={r.id}><td>{r.name} <span className="muted">({r.country_name})</span></td>
                <td className="num"><b>{r.to_first}</b> years <span className="muted">({r.found}–{r.first})</span></td></tr>)}
            </tbody></table></div>
            {d.waiting.length ? <div><h4>Found, not yet producing</h4><table className="small"><tbody>
              {d.waiting.slice(0, 10).map((r) => <tr key={r.id}><td>{r.name} <span className="muted">({r.country_name})</span></td>
                <td className="num">waiting <b>{r.waiting_so_far}</b> years</td></tr>)}
            </tbody></table></div> : null}
          </div>
          <p className="caption">Worked out from the fields on the map with a discovery and first-output year (official lists for Norway, the UK and New Zealand,
            GEM where saved, Wikidata and the typed-in giants). Middle values, not a forecast for any one field; whole basins left out.</p>
        </div>
      ) : null}
      {dec?.fields ? (
        <div className="card">
          <div className="card-head"><h3>How fast fields run down</h3></div>
          <p style={{ marginTop: 0 }}>After its peak the middle field&apos;s output falls {dec.drop_per_year !== null ? <>about <b>{dec.drop_per_year}% a year</b></> : "year by year"}.
            {" "}{dec.fields} fields that peaked at {dec.peak_min} thousand boe a day or more; grey: the biggest.</p>
          <DeclineChart d={dec} />
          <p className="caption">Yearly output as a share of each field&apos;s own peak (Sodir for Norway, NSTA for the UK, and any other field with a yearly series).
            New wells and add-ons can lift a field again, so single fields wander; the middle line is the usual shape.</p>
        </div>
      ) : null}
      {nz ? (
        <div className="card">
          <div className="card-head"><h3>New Zealand&apos;s fields ahead</h3><Link className="small" href="/entity/NZL#fields">NZ card</Link></div>
          <OutlookChart o={nz} />
          <p className="caption">MBIE&apos;s expected oil and gas output by field, from the petroleum reserves table (gas turned to barrels of oil equivalent). An outlook, not a promise.</p>
        </div>
      ) : null}
    </>
  );
}

export default function SectorFields({ kind, setKind }: { kind: string; setKind: (k: string) => void }) {
  const [country, setCountry] = useState("");
  const [status, setStatus] = useState("");
  const [text, setText] = useState("");
  const [sort, setSort] = useState("output");
  const [limit, setLimit] = useState(PAGE);
  const [d, setD] = useState<FieldList | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { setLimit(PAGE); }, [kind, country, status, text, sort]);
  useEffect(() => {
    const t = setTimeout(() => get<FieldList>("/sectors/fields", { kind: kind || undefined, country: country || undefined, status: status || undefined,
      q: text || undefined, sort, limit }).then((x) => { setD(x); setError(null); }).catch((e) => setError(String(e.message || e))), text ? 300 : 0);
    return () => clearTimeout(t);
  }, [kind, country, status, text, sort, limit]);
  const ask = () => d && openAsk({ title: `Biggest ${kind ? fieldKindName(kind).toLowerCase() + " " : "oil and gas "}fields`, page: `/sectors?tab=fields${kind ? `&kind=${kind}` : ""}`,
    parts: [{ key: "data", kind: "data", label: "Fields", text: d.rows.slice(0, 40).map((r) =>
      `${r.name} (${r.country_name}, ${fieldKindName(r.kind)}): ${r.boe_kbd !== null ? boe(r.boe_kbd) + " in " + r.year : "no output figure"}`
      + `${r.reserves_mboe !== null ? `, reserves ${mboe(r.reserves_mboe)}` : ""}; run by ${r.operator ?? "?"}; found ${r.found ?? "?"}, first output ${r.first ?? "?"}`).join("\n") }] });
  return (
    <>
      <FieldLeadTimes />
      <div className="card" style={{ gridColumn: "1 / -1" }}>
        <div className="card-head">
          <h3>{kind ? `Biggest ${kind === "gas" ? "gas" : "oil"} fields` : "Biggest oil and gas fields"}</h3>
          <span className="chips-row small"><Link href="/?show=big_fields">All on the map</Link><CardAsk onAsk={ask} /></span>
        </div>
        <div className="chips-row small" role="group" aria-label="Oil or gas">
          <button className={`chip${!kind ? " on" : ""}`} aria-pressed={!kind} onClick={() => setKind("")}>All</button>
          {[["oil", "Oil (and oil and gas)"], ["gas", "Gas (and oil and gas)"]].map(([k, n]) => (
            <button key={k} className={`chip${kind === k ? " on" : ""}`} aria-pressed={kind === k} onClick={() => setKind(k)}>
              <i className="dot-sw" style={{ background: fieldKindColour(k) }} />{n} <span className="muted">{(d?.counts[k] ?? 0) + (d?.counts.both ?? 0)}</span></button>))}
        </div>
        <div className="chips-row small">
          <label>Country{" "}<select value={country} onChange={(e) => setCountry(e.target.value)}><option value="">Any</option>
            {(d?.countries ?? []).map((c) => <option key={c.entity_id} value={c.entity_id}>{c.name}</option>)}</select></label>
          <label>Status{" "}<select value={status} onChange={(e) => setStatus(e.target.value)}><option value="">Any</option>
            {Object.entries(FIELD_STATUS_WORDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
          <label>Sort by{" "}<select value={sort} onChange={(e) => setSort(e.target.value)}>
            <option value="output">Output</option><option value="reserves">Reserves left</option><option value="found">Oldest first</option><option value="name">Name</option></select></label>
          <input type="search" placeholder="Find a field or company" value={text} onChange={(e) => setText(e.target.value)} aria-label="Find a field or company" />
        </div>
        {error ? <p className="error">{error}</p> : !d ? <p className="muted">Loading…</p> : !d.stored ? (
          <p className="muted">No fields stored yet. A refresh reads Norway&apos;s, the UK&apos;s and New Zealand&apos;s official lists and Wikidata (Settings &gt; Sectors:
            Oil and gas fields); for the rest of the world save GEM&apos;s Global Oil and Gas Extraction Tracker into var\manual\gem_oil_gas_fields and run load.bat gem_oil_gas_fields.</p>
        ) : (
          <>
            <p className="small muted" style={{ margin: "0 0 .4rem" }}>{d.total.toLocaleString()} field{d.total === 1 ? "" : "s"}{d.total > d.rows.length ? `, the first ${d.rows.length} shown` : ""}.</p>
            <FieldTable rows={d.rows} showKind={!kind} />
            {d.total > d.rows.length ? <p><button className="link" onClick={() => setLimit(limit + PAGE)}>Show {Math.min(PAGE, d.total - d.rows.length)} more</button></p> : null}
          </>
        )}
        <p className="caption">
          Output is oil (with condensate and NGLs) plus gas turned to barrels of oil equivalent (about 6.3 boe per thousand m³), a day, in the year shown.
          Share is of the country&apos;s oil or gas output that year (Energy Institute figures via OWID). * the newest figure is over three years old.
          From {d?.sources.join(", ") ?? "several lists"}: Norway, the UK and New Zealand are complete; elsewhere only GEM (if saved), Wikidata and the typed-in giants.
          {" "}{FIELD_KINDS.map(([k, n, c]) => <span key={k} style={{ marginRight: 8 }}><i className="dot-sw" style={{ background: c }} />{n}</span>)}
        </p>
      </div>
    </>
  );
}

/** The oil or gas sector page's card: its biggest fields, how long they take, and how fast they run down. */
export function FieldsCard({ x, sector }: { x: Extract<SectorExtraction, { kind: "fields" }>; sector: string }) {
  const word = x.sector === "gas" ? "gas" : "oil";
  return (
    <div className="card" id="fields">
      <div className="card-head">
        <h3>Biggest {word} fields <Help note="sectors_fields" /></h3>
        <span className="chips-row small"><Link href={`/sectors?tab=fields&kind=${x.sector}`}>All {x.total} fields</Link><Link href="/?show=big_fields">On the map</Link></span>
      </div>
      {x.all ? <p style={{ margin: "0 0 .3rem" }}>A new field takes about <b>{x.all.to_first} years</b> from discovery to first output
        {x.lead?.length ? <> ({x.lead.map((l) => `${l.name.toLowerCase()} ${l.to_first}`).join(", ")})</> : null}
        {x.decline?.drop_per_year ? <>, and once past its peak falls about <b>{x.decline.drop_per_year}% a year</b></> : null}.</p> : null}
      {x.fields.length ? <FieldTable rows={x.fields} /> : (
        <p className="muted small">{x.stored ? `No ${word} fields in the lists yet.` : "No fields stored yet: a refresh reads them (Settings > Sectors: Oil and gas fields)."}</p>)}
      <p className="caption">{sector}: biggest fields on the map by output (thousand barrels of oil equivalent a day). <Link href="/sectors?tab=fields">Lead times and run-down curves</Link>.</p>
    </div>
  );
}

function PlantTable({ rows, kind }: { rows: PlantRow[]; kind: "steel" | "cement" }) {
  return (
    <div className="table-scroll">
      <table className="small mine-table">
        <thead><tr><th>Plant</th><th>{kind === "steel" ? "How it makes steel" : "Kind"}</th><th>Country</th><th className="num">Capacity</th><th>Owners</th><th className="num">Opened</th><th /></tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={r.id} className={r.country === "NZL" ? "selected" : ""}>
            <td>{r.wiki ? <a href={r.wiki} target="_blank" rel="noreferrer">{r.name}</a> : r.name}{r.status && r.status !== "operating" ? <span className="muted"> · {r.status}</span> : null}</td>
            <td>{kind === "steel" ? <><i className="dot-sw" style={{ background: steelRouteColour(r.route) }} />{steelRouteName(r.route)}</>
              : r.route === "grinding" ? "Grinding only" : r.route === "integrated" ? "Makes clinker" : "–"}</td>
            <td>{r.country_name ?? "–"}</td>
            <td className="num">{capacity(r.capacity, kind)}</td>
            <td>{r.owners ?? "–"}</td>
            <td className="num">{r.opened ?? "–"}</td>
            <td><Link href={mapHref(r, `${kind}_plants`)} title="Show it on the map">Map</Link></td>
          </tr>))}</tbody>
      </table>
    </div>
  );
}

/** The steel or cement sector page's card: the biggest plants, and capacity by country. */
export function PlantsCard({ x }: { x: Extract<SectorExtraction, { kind: "plants" }> }) {
  return (
    <div className="card" id="plants">
      <div className="card-head">
        <h3>Biggest {x.plant} plants</h3>
        <span className="chips-row small"><Link href={`/layers/${x.plant}_plants`}>All {x.total} plants</Link><Link href={`/?show=${x.plant}_plants`}>On the map</Link></span>
      </div>
      {!x.stored ? <p className="muted small">No plants stored yet: save GEM&apos;s {x.plant === "steel" ? "Global Iron and Steel Tracker" : "Global Cement and Concrete Tracker"} into
        var\manual\gem_{x.plant}_plants and run load.bat gem_{x.plant}_plants.</p> : (
        <>
          {x.plant === "steel" && Object.keys(x.routes).length ? <p className="small" style={{ margin: "0 0 .3rem" }}>
            {Object.entries(x.routes).map(([k, n]) => <span key={k} style={{ marginRight: 10 }}><i className="dot-sw" style={{ background: steelRouteColour(k) }} />{steelRouteName(k)}: <b>{n}</b></span>)}</p> : null}
          <PlantTable rows={x.rows} kind={x.plant} />
          {x.by_country.length ? <p className="small"><b>Most capacity:</b> {x.by_country.slice(0, 8).map((c) => `${c.name} ${capacity(c.capacity, x.plant)}`).join(" · ")}</p> : null}
        </>)}
      <p className="caption">Global Energy Monitor&apos;s tracker (CC BY 4.0), operating plants counted for capacity.</p>
    </div>
  );
}

/** A country's card: its biggest oil and gas fields with their share of its output, the official outlook, and its plants. */
export function CountryFieldsCard({ entity, name }: { entity: string; name: string }) {
  const [d, setD] = useState<CountryFields | null>(null);
  useEffect(() => { get<CountryFields>(`/entities/${entity}/fields`).then(setD).catch(() => setD(null)); }, [entity]);
  if (!d || (!d.fields.length && !Object.keys(d.plants).length)) return null;
  const ask = () => openAsk({ title: `${name}'s oil and gas fields`, page: `/entity/${entity}#fields`,
    parts: [{ key: "data", kind: "data", label: "Fields", text: d.fields.map((r) => `${r.name}: ${r.boe_kbd !== null ? boe(r.boe_kbd) + " in " + r.year : "no output"}`
      + `${r.oil_country ? `, ${r.oil_country}% of oil` : ""}${r.gas_country ? `, ${r.gas_country}% of gas` : ""}${r.reserves_mboe !== null ? `, reserves ${mboe(r.reserves_mboe)}` : ""}`).join("\n") }] });
  return (
    <div className="card" id="fields">
      <div className="card-head"><h3>Oil and gas fields, steel and cement</h3>
        <span className="chips-row small"><Link href={`/sectors?tab=fields`}>All fields</Link><CardAsk onAsk={ask} /></span></div>
      {d.fields.length ? <>
        {d.covered && (d.covered.oil || d.covered.gas) ? <p className="small muted" style={{ marginTop: 0 }}>The fields listed make up about
          {d.covered.oil ? ` ${d.covered.oil}% of ${name}'s oil` : ""}{d.covered.oil && d.covered.gas ? " and" : ""}{d.covered.gas ? ` ${d.covered.gas}% of its gas` : ""}.</p> : null}
        <FieldTable rows={d.fields} />
        {d.total > d.fields.length ? <p className="small"><Link href={`/sectors?tab=fields`}>{d.total - d.fields.length} more</Link></p> : null}
      </> : null}
      {d.outlook ? <><h4>Expected output by field</h4><OutlookChart o={d.outlook} height={180} /></> : null}
      {Object.entries(d.plants).map(([k, p]) => (
        <p key={k} className="small"><b>{k === "steel" ? "Steel plants" : "Cement plants"}:</b> {p.count}, {capacity(p.capacity, k as "steel" | "cement")} operating
          {p.top.length ? ` (${p.top.map((t) => t.name).join(", ")})` : ""} · <Link href={`/?show=${k}_plants`}>map</Link></p>))}
    </div>
  );
}
