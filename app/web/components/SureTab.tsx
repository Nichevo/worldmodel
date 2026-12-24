"use client";

// Data status > Where sources disagree: every measure with two or more sources, how often they
// disagree (each country's latest year they share), the countries furthest apart, gaps that look
// like our own mistake rather than a real dispute, and the disputed kinds of number.
import Link from "next/link";
import { Fragment, useEffect, useMemo, useState } from "react";
import { Guarded } from "@/components/Grid";
import { api, type Indicator, type SureKinds, type SureMark, type SureSummary } from "@/lib/api";
import { formatValue } from "@/lib/format";
import { MARK_NAMES, gapText, loadSureKinds } from "@/lib/sure";
import EntityName from "@/components/EntityName";

const SHOWN: SureMark[] = ["solid", "some", "disputed", "differ", "one"];

export default function SureTab() {
  const [s, setS] = useState<SureSummary | null>(null);
  const [kinds, setKinds] = useState<SureKinds | null>(null);
  const [inds, setInds] = useState<Indicator[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [domain, setDomain] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  useEffect(() => {
    api.sureSummary().then(setS).catch((e) => setError(String(e.message || e)));
    loadSureKinds().then(setKinds);
    api.indicators().then(setInds).catch(() => {});
  }, []);
  const names = useMemo(() => new Map(inds.map((i) => [i.indicator_id, i.name])), [inds]);
  const byKind = useMemo(() => {
    const out = new Map<string, { name: string; why: string; ids: string[]; countries: string[] | null | undefined }>();
    for (const [id, k] of Object.entries(kinds?.kinds ?? {})) {
      const e = out.get(k.id) ?? { name: k.name, why: k.why, ids: [], countries: k.countries };
      e.ids.push(id);
      out.set(k.id, e);
    }
    return [...out.values()];
  }, [kinds]);
  if (error) return <p className="error">{error}</p>;
  if (!s) return <p className="muted">Comparing the sources…</p>;
  const domains = [...new Set(s.measures.map((m) => m.domain))].sort();
  const shown = s.measures.filter((m) => (!domain || m.domain === domain)
    && (!q || m.name.toLowerCase().includes(q.toLowerCase()) || m.sources.some((x) => x.name.toLowerCase().includes(q.toLowerCase()))));
  return (
    <Guarded>
      <div className="card">
        <p className="small ink-2" style={{ marginTop: 0 }}>
          Where two or more sources give the same figure, the app compares them for each country and year. A source that copies
          another (the World Bank&apos;s population figures are the UN&apos;s) is not a second opinion and is left out of the
          gap. The marks show beside figures across the app; Settings &gt; Look of charts &gt; How sure marks turns them off.
        </p>
        <div className="sure-key">
          <span><i className="sure-dot sure-solid" />Solid: under 3% apart (0.3 points for rates)</span>
          <span><i className="sure-dot sure-some" />Some disagreement: 3% to 15%</span>
          <span><i className="sure-dot sure-disputed" />Disputed: over 15%, or a known dispute</span>
          <span><i className="sure-dot sure-differ" />Measures differ: the sources count different things</span>
          <span><i className="sure-dot sure-none sure-kind" />Disputed kind of number, even with one source</span>
        </div>
        <p className="small muted" style={{ marginBottom: 0 }}>The CIA World Factbook&apos;s figures are often projections from older counts:
          on its own it can make a figure &quot;some disagreement&quot; at most.</p>
      </div>

      {s.check.length > 0 && (
        <div className="card">
          <h3>Looks like our mistake, not a dispute</h3>
          <ul className="small plain">
            {s.check.map((c) => <li key={c.indicator_id}><Link href={`/sources?ind=${c.indicator_id}`}>{c.name}</Link>: <span className="ink-2">{c.why}</span></li>)}
          </ul>
        </div>
      )}

      <div className="card">
        <div className="table-tools">
          <input type="search" placeholder="Find a measure or source" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Find a measure or source" />
          <label className="small">Topic <select value={domain} onChange={(e) => setDomain(e.target.value)}>
            <option value="">All</option>{domains.map((d) => <option key={d} value={d}>{d}</option>)}</select></label>
          <span className="small muted">{shown.length} measures, most disputed first. Each country&apos;s latest year since {s.year_from} with two or more sources.</span>
        </div>
        <div className="table-scroll">
          <table className="summary-table">
            <thead><tr><th>Measure</th><th>Sources</th><th className="num">Countries</th><th className="num">Middle gap</th>
              <th className="num">Over 20% apart</th><th>Marks</th></tr></thead>
            <tbody>
              {shown.map((m) => (
                <Fragment key={m.indicator_id}>
                  <tr onClick={() => setOpen(open === m.indicator_id ? null : m.indicator_id)} style={{ cursor: "pointer" }}>
                    <td><button className="link" aria-expanded={open === m.indicator_id}>{open === m.indicator_id ? "▾" : "▸"} {m.name}</button>
                      {m.differ && <div className="small" style={{ color: "#4a5fc1" }}>Measures differ: {m.differ}</div>}
                      {m.kind && <div className="small muted">Disputed kind: {m.kind.name.toLowerCase()}</div>}</td>
                    <td className="small">{m.sources.map((x) => x.name).join(", ")}</td>
                    <td className="num">{m.countries}</td>
                    <td className="num">{gapText(m.median_gap, m.in_points)}</td>
                    <td className="num">{m.over_20}</td>
                    <td style={{ minWidth: 160 }}><MarkBar counts={m.counts} total={m.countries} /></td>
                  </tr>
                  {open === m.indicator_id && (
                    <tr><td colSpan={6}>
                      <p className="small" style={{ margin: "4px 0" }}>Furthest apart (latest shared year):</p>
                      <table className="summary-table small"><tbody>
                        {m.top.map((t) => (
                          <tr key={t.entity_id}>
                            <td><i className={`sure-dot sure-${t.mark}`} /> <Link href={`/sources?ind=${m.indicator_id}&e=${t.entity_id}`}>{t.name}</Link> {t.year}</td>
                            <td className="num">{gapText(t.gap, m.in_points)}</td>
                            <td>{t.values.map(([n, v, rep]) => `${n} ${formatValue(v, m.unit, 2)}${rep ? " (repeats)" : ""}`).join(" · ")}</td>
                          </tr>
                        ))}
                      </tbody></table>
                      <Link className="small" href={`/sources?ind=${m.indicator_id}`}>Every country on Sources compared</Link>
                    </td></tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {byKind.length > 0 && (
        <div className="card">
          <h3>Disputed kinds of number</h3>
          <p className="small ink-2" style={{ marginTop: 0 }}>Some numbers are argued about by their nature, even when only one source
            gives them. Their figures carry a striped mark and the reason, whatever the sources say.</p>
          <table className="summary-table small"><tbody>
            {byKind.map((k) => (
              <tr key={k.name}>
                <td style={{ whiteSpace: "nowrap" }}><i className="sure-dot sure-none sure-kind" /> <b>{k.name}</b>
                  {k.countries ? <div className="muted">only for {k.countries.map((c, i) => <span key={c}>{i ? ", " : ""}<EntityName id={c} /></span>)}</div> : null}</td>
                <td>{k.why}</td>
                <td>{k.ids.slice(0, 12).map((id, n) => (
                  <Fragment key={id}>{n ? ", " : ""}<Link href={`/indicator/${id}`}>{names.get(id) ?? id}</Link></Fragment>))}
                  {k.ids.length > 12 ? ` and ${k.ids.length - 12} more` : ""}</td>
              </tr>
            ))}
          </tbody></table>
        </div>
      )}
    </Guarded>
  );
}

function MarkBar({ counts, total }: { counts: Record<SureMark, number>; total: number }) {
  return (
    <div className="sure-bar" title={SHOWN.filter((m) => counts[m]).map((m) => `${MARK_NAMES[m]}: ${counts[m]}`).join("\n")}>
      {SHOWN.filter((m) => counts[m]).map((m) => (
        <span key={m} className={`sure-${m === "one" ? "none" : m}`} style={{ width: `${(100 * counts[m]) / Math.max(total, 1)}%` }} />
      ))}
    </div>
  );
}
