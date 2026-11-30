"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { get } from "@/lib/api";

// What if it's cut: pick a chokepoint, an undersea cable or a pipeline and see which countries
// lean on it most (rough figures, from the routes in contract whatif.yaml and the loaded networks).
type Kind = "chokepoint" | "cables" | "gas_pipelines" | "oil_pipelines";
type Options = { chokepoints: string[]; cables: { id: string; name: string }[]; gas_pipelines: { id: string; name: string }[]; oil_pipelines: { id: string; name: string }[] };
type ChokeRow = { entity_id: string; name: string; share: number; usd: number; total_usd: number; partners: string[] };
type NetRow = { entity_id: string; name: string; left: number; had: number; others: string[] };
type Answer = { name?: string; year?: number; rows: (ChokeRow | NetRow)[]; note?: string; error?: string; count?: number };

const KIND_LABEL: Record<Kind, string> = { chokepoint: "Chokepoint", cables: "Undersea cable", gas_pipelines: "Gas pipeline", oil_pipelines: "Oil pipeline" };
const usd = (v: number) => v >= 1e9 ? `$${(v / 1e9).toFixed(1)} bn` : `$${(v / 1e6).toFixed(0)} m`;

export default function WhatIfView({ initialKind, initialId }: { initialKind?: string; initialId?: string }) {
  const [opts, setOpts] = useState<Options | null>(null);
  const [kind, setKind] = useState<Kind>((initialKind as Kind) || "chokepoint");
  const [id, setId] = useState(initialId ?? "Strait of Hormuz");
  const [ans, setAns] = useState<Answer | null>(null);
  const [filter, setFilter] = useState("");
  useEffect(() => { get<Options>("/whatif/options").then(setOpts).catch(() => setOpts({ chokepoints: [], cables: [], gas_pipelines: [], oil_pipelines: [] })); }, []);
  useEffect(() => {
    if (!id) return;
    let live = true;
    setAns(null);
    const path = kind === "chokepoint" ? `/whatif/chokepoint/${encodeURIComponent(id)}` : `/whatif/${kind}/${encodeURIComponent(id)}`;
    get<Answer>(path).then((a) => live && setAns(a)).catch(() => live && setAns({ rows: [], error: "Could not work it out: is the app's server running?" }));
    return () => { live = false; };
  }, [kind, id]);
  const list = kind === "chokepoint" ? (opts?.chokepoints ?? []).map((n) => ({ id: n, name: n })) : (opts?.[kind] ?? []);
  const shown = list.filter((o) => !filter || o.name.toLowerCase().includes(filter.toLowerCase())).slice(0, 400);
  const pickKind = (k: Kind) => {
    setKind(k);
    const first = k === "chokepoint" ? opts?.chokepoints[0] : opts?.[k][0]?.id;
    setId(first ?? "");
  };
  return (
    <div className="card" id="whatif">
      <h3>What if it&apos;s cut</h3>
      <div className="row" style={{ gap: 10, flexWrap: "wrap", alignItems: "center" }}>
        <div className="seg">{(Object.keys(KIND_LABEL) as Kind[]).map((k) => (
          <button key={k} className={kind === k ? "on" : ""} aria-pressed={kind === k} onClick={() => pickKind(k)}>{KIND_LABEL[k]}s</button>))}</div>
        {kind !== "chokepoint" && list.length > 30 && <input type="search" placeholder="Filter by name" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter by name" />}
        <select value={id} onChange={(e) => setId(e.target.value)} aria-label={`Pick a ${KIND_LABEL[kind].toLowerCase()}`} style={{ maxWidth: 360 }}>
          {!shown.some((o) => o.id === id) && id && <option value={id}>{id}</option>}
          {shown.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
        </select>
      </div>
      {opts && kind !== "chokepoint" && !list.length && <p className="small muted">None loaded yet: a refresh fetches cables; pipelines come from Global Energy Monitor files saved by hand (see Data status).</p>}
      {!ans && id && <p className="small muted">Working it out…</p>}
      {ans?.error && <p className="small">{ans.error}</p>}
      {ans && !ans.error && kind === "chokepoint" && (
        <>
          <p className="small muted">If {ans.name} closed: each country&apos;s share of its goods trade on routes through it{ans.year ? ` (CEPII BACI, ${ans.year})` : ""}. {ans.count} countries trade through it.</p>
          <div className="whatif-bars">
            {(ans.rows as ChokeRow[]).map((r) => (
              <div key={r.entity_id} className="whatif-row" title={`${usd(r.usd)} of ${usd(r.total_usd)}; mostly with ${r.partners.join(", ")}`}>
                <Link href={`/entity/${r.entity_id}#whatif`} className="small">{r.name}</Link>
                <span className="stress-bar"><span style={{ width: `${Math.min(100, r.share * 100)}%`, background: r.entity_id === "NZL" ? "var(--ink)" : "#e8930c" }} /></span>
                <span className="small">{(r.share * 100).toFixed(r.share < 0.1 ? 1 : 0)}%</span>
                <span className="small muted whatif-with">{usd(r.usd)} · {r.partners.join(", ")}</span>
              </div>
            ))}
          </div>
        </>
      )}
      {ans && !ans.error && kind !== "chokepoint" && (
        <>
          <p className="small muted">If {ans.name} were cut: the countries it reaches, and how many other {kind === "cables" ? "cables" : "pipelines of the kind"} each has left.</p>
          <table className="small"><thead><tr><th>Country</th><th>Left</th><th>The others</th></tr></thead>
            <tbody>{(ans.rows as NetRow[]).map((r) => (
              <tr key={r.entity_id}><td>{r.name}</td>
                <td>{r.left === 0 ? <b style={{ color: "#c92a2a" }}>none left</b> : `${r.left} of ${r.had}`}</td>
                <td className="muted">{r.others.join(", ")}{r.left > r.others.length ? ", …" : ""}</td></tr>))}</tbody></table>
        </>
      )}
      {ans?.note && <p className="caption">{ans.note}</p>}
    </div>
  );
}

// A country's own share of trade through each chokepoint, for its page.
export function WhatIfCountry({ entity, name }: { entity: string; name: string }) {
  const [d, setD] = useState<{ year: number | null; chokepoints: { name: string; share: number; usd: number; rank: number | null; of: number }[] } | null>(null);
  useEffect(() => {
    let live = true;
    get<typeof d>(`/whatif/country/${encodeURIComponent(entity)}`).then((r) => live && setD(r)).catch(() => live && setD(null));
    return () => { live = false; };
  }, [entity]);
  const rows = (d?.chokepoints ?? []).filter((c) => c.share > 0);
  if (!d || !rows.length) return null;
  return (
    <div className="card" id="whatif">
      <div className="card-head"><h3>Trade through chokepoints</h3>
        <Link href="/transport?tab=whatif" className="small">What if it&apos;s cut →</Link></div>
      <p className="small muted">Share of {name}&apos;s goods trade on routes through each strait or canal (rough{d.year ? `; CEPII BACI ${d.year}` : ""}).</p>
      <div className="whatif-bars">
        {rows.map((c) => (
          <div key={c.name} className="whatif-row">
            <Link href={`/transport?tab=whatif&kind=chokepoint&id=${encodeURIComponent(c.name)}`} className="small">{c.name}</Link>
            <span className="stress-bar"><span style={{ width: `${Math.min(100, c.share * 100)}%`, background: "#e8930c" }} /></span>
            <span className="small">{(c.share * 100).toFixed(c.share < 0.1 ? 1 : 0)}%</span>
            <span className="small muted whatif-with">{usd(c.usd)}{c.rank ? ` · #${c.rank} of ${c.of}` : ""}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
