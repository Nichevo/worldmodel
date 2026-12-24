"use client";

import Link from "next/link";
import { Fragment, useEffect, useMemo, useState } from "react";
import { api, type Dataset, type Meta } from "@/lib/api";
import { countText, dayText, utc } from "@/lib/format";
import { ago } from "@/lib/guide";
import { useRows } from "@/lib/rows";

// Data status > What is loaded > Datasets: one line per dataset, 50 at a time. Press one for its indicators and every
// copy of it that is kept.
type Status = { label: string; tone: "ok" | "warn" | "off"; note: string; is: "loaded" | "none" | "old" | "asked" };

// One plain status per dataset: not connected, nothing loaded, sample data, an old release, then live.
function statusOf(d: Dataset, meta: Meta | null): Status {
  if (d.status === "planned") return { label: "Not connected yet", tone: "off", note: "Planned source; no connector yet.", is: "none" };
  if (d.on_demand) {
    const w = d.on_demand;
    return {
      label: "On demand", tone: "ok", is: "asked",
      note: `Fetched by the app when you open a page, never in a refresh. ${w.stored} pages stored${w.stale ? ` (${w.stale} due for their monthly refresh)` : ""}; ` +
        `${w.budget.used} of today's ${w.budget.limit} fetches used. Background fetching is ${w.background ? "on" : "off"} (Settings).`,
    };
  }
  if (!d.latest_vintage) return { label: "Nothing loaded", tone: "warn", note: "Connected, but nothing loaded yet: it needs a refresh, a key or a file you save.", is: "none" };
  if (meta?.is_sample) return { label: "Sample", tone: "warn", note: "Bundled sample. Run a refresh for the latest release.", is: "loaded" };
  const releaseYear = parseInt(d.latest_vintage.release, 10);
  if (releaseYear && new Date().getFullYear() - releaseYear > 2)
    return { label: "Old release", tone: "warn", note: `Release ${d.latest_vintage.release}; a newer one is likely out.`, is: "old" };
  return { label: "Live", tone: "ok", note: "The latest fetched release is in use.", is: "loaded" };
}

const span = (a: number | null, b: number | null) => (a === null || b === null ? "–" : a === b ? `${a}` : `${a}–${b}`);
type Show = "all" | "none" | "old";

export default function Datasets({ meta }: { meta: Meta | null }) {
  const [sets, setSets] = useState<Dataset[] | null>(null);
  const [q, setQ] = useState("");
  const [show, setShow] = useState<Show>("all");
  const [open, setOpen] = useState<string | null>(null);
  useEffect(() => { api.datasets().then((l) => setSets(l.filter((d) => d.source_id !== "worldmodel"))).catch(() => setSets([])); }, []);
  const list = useMemo(() => (sets ?? []).map((d) => ({ d, st: statusOf(d, meta) })), [sets, meta]);
  const n = (is: Status["is"]) => list.filter((x) => x.st.is === is).length;
  const needle = q.trim().toLowerCase();
  const shown = useMemo(() => list.filter(({ d, st }) => (show === "all" || st.is === show)
    && (!needle || `${d.name} ${d.short_name} ${d.publisher} ${d.source_id} ${d.indicators.map((i) => `${i.name} ${i.domain}`).join(" ")}`.toLowerCase().includes(needle))), [list, show, needle]);
  const { rows, more } = useRows(shown, { what: "datasets", again: `${show}|${needle}` });
  if (!sets) return <div className="card"><p className="muted">Loading…</p></div>;
  return (
    <div className="card">
      <div className="chips-row small">
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a dataset or a figure in one" aria-label="Find a dataset" style={{ width: 240 }} />
        <span className="seg" role="group" aria-label="Show">
          {([["all", `All ${list.length}`], ["none", `Nothing loaded ${n("none")}`], ["old", `Old release ${n("old")}`]] as [Show, string][]).map(([k, l]) => (
            <button key={k} className={show === k ? "on" : ""} aria-pressed={show === k} onClick={() => setShow(k)}>{l}</button>))}
        </span>
      </div>
      {shown.length === 0 ? <p className="muted small">None here.</p> : (
        <div className="table-scroll">
          <table className="datasets">
            <thead>
              <tr><th>Dataset</th><th>Status</th><th>Release</th><th>Fetched</th><th className="num">Indicators</th><th className="num">Places</th><th>Years</th></tr>
            </thead>
            <tbody>
              {rows.map(({ d, st }) => {
                const inds = d.indicators;
                const first = inds.length ? Math.min(...inds.map((i) => i.first_year ?? 9999)) : null;
                const last = inds.length ? Math.max(...inds.map((i) => i.last_year ?? 0)) : null;
                const est = inds.length ? Math.max(...inds.map((i) => i.last_estimate_year ?? 0)) : null;
                const isOpen = open === d.source_id;
                return (
                  <Fragment key={d.source_id}>
                    <tr className="clickable" onClick={() => setOpen(isOpen ? null : d.source_id)} aria-expanded={isOpen}>
                      <td><b>{d.short_name}</b><div className="small muted">{d.publisher}</div></td>
                      <td><span className={`status ${st.tone}`} title={st.note}>{st.label}</span></td>
                      <td className="nowrap">{d.latest_vintage ? dayText(d.latest_vintage.release) : "–"}</td>
                      <td className="nowrap">{d.latest_vintage ? <>{dayText(utc(d.latest_vintage.retrieved_at))}<div className="small muted">{ago(d.latest_vintage.retrieved_at)}</div></> : "–"}</td>
                      <td className="num">{inds.length || "–"}</td>
                      <td className="num">{inds.length ? countText(Math.max(...inds.map((i) => i.countries))) : "–"}</td>
                      <td className="nowrap">{span(first, last)}{est && last && est < last ? <div className="small muted">estimates to {est}</div> : null}</td>
                    </tr>
                    {isOpen && <tr className="detail"><td colSpan={7}><About d={d} note={st.note} meta={meta} /></td></tr>}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>)}
      {more}
    </div>
  );
}

// The opened line: its full name, its indicators, and the copies kept (a refresh adds one; older ones are kept as history).
function About({ d, note, meta }: { d: Dataset; note: string; meta: Meta | null }) {
  const kept = (meta?.vintages ?? []).filter((v) => v.source_id === d.source_id).sort((a, b) => b.retrieved_at.localeCompare(a.retrieved_at));
  return (
    <div className="dataset-about">
      <p className="small ink-2" style={{ margin: "0 0 6px" }}>{d.name}. {note} Updates: {d.cadence}. <Link href={`/guide/${d.source_id}`}>Columns, examples and API notes</Link></p>
      {d.indicators.length > 0 ? (
        <table>
          <thead><tr><th>Indicator</th><th>Topic</th><th>Years</th><th>Estimates to</th><th className="num">Places</th><th className="num">Values</th></tr></thead>
          <tbody>
            {d.indicators.map((i) => (
              <tr key={i.indicator_id}>
                <td><Link href={`/indicator/${encodeURIComponent(i.indicator_id)}`}>{i.name}</Link></td><td>{i.domain.replaceAll("_", " ")}</td><td className="nowrap">{span(i.first_year, i.last_year)}</td>
                <td>{i.last_estimate_year ?? "–"}</td><td className="num">{countText(i.countries)}</td><td className="num">{countText(i.row_count)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : <p className="small muted" style={{ margin: "0 0 6px" }}>No indicators: it feeds maps, events or pages.</p>}
      {kept.length > 0 && (
        <table className="small" style={{ marginTop: 10 }}>
          <thead><tr><th>Copy kept</th><th>Fetched</th><th /><th>From</th></tr></thead>
          <tbody>{kept.map((v) => (
            <tr key={v.vintage}><td className="nowrap">{v.vintage}</td><td className="nowrap">{dayText(utc(v.retrieved_at))}</td><td>{v.is_latest ? "In use" : ""}</td>
              <td className="muted" style={{ wordBreak: "break-all" }}>{v.origin}</td></tr>))}</tbody>
        </table>)}
    </div>
  );
}
