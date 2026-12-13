"use client";

// Leaders and outcomes: each head of government's time in office, with growth and inflation averaged over
// those years and the change in unemployment, government debt and life expectancy, beside the same for
// peers over the same years. Green where it went better than the peers did.

import { useEffect, useState } from "react";
import { analysis, type Leaders } from "@/lib/analysis";
import { formatValue } from "@/lib/format";

const SHOW = 12;
const SHORT: Record<string, string> = { gdp_growth: "GDP growth", inflation: "Inflation", unemployment: "Unemployment",
  govt_debt_gdp: "Government debt", life_expectancy: "Life expectancy" };

export default function LeadersCard({ entity, name }: { entity: string; name: string }) {
  const [got, setGot] = useState<Leaders | null>(null);
  const [all, setAll] = useState(false);
  useEffect(() => {
    setGot(null);
    analysis.leaders(entity).then(setGot).catch(() => setGot(null));
  }, [entity]);
  if (!got || !got.terms.length) return null;
  const terms = [...got.terms].reverse();
  const list = all ? terms : terms.slice(0, SHOW);
  const peerNames = got.peers.map((p) => got.peer_names[p] ?? p).join(", ");
  const sign = (v: number, how: string) => (how === "change" && v > 0 ? "+" : "");

  return (
    <div className="card" id="leaders">
      <h3>Leaders and outcomes <span className="small ink-2">· {name}, {got.office === "state" ? "heads of state" : "heads of government"}</span></h3>
      <div style={{ overflowX: "auto" }}>
        <table className="leaders-table">
          <thead>
            <tr>
              <th>Leader</th><th>In office</th>
              {got.figures.map((f) => (
                <th key={f.indicator_id} className="num" title={f.how === "mean" ? "Average over the years in office" : "Change from the year before taking office to the last year"}>
                  {SHORT[f.indicator_id] ?? f.name}<br /><span className="muted small">{f.how === "mean" ? "average" : "change"}</span>
                </th>
              ))}
              <th className="num">Better than peers</th>
            </tr>
          </thead>
          <tbody>
            {list.map((t) => (
              <tr key={t.from}>
                <td><i className="party-chip" style={{ background: t.color ?? "var(--muted)" }} title={t.party ?? ""} /> {t.leader}
                  {t.party ? <div className="muted small">{t.party}</div> : null}</td>
                <td className="small">{t.from.slice(0, 4)}–{t.to ? t.to.slice(0, 4) : "now"}</td>
                {t.cells.map((c, i) => {
                  const f = got.figures[i];
                  return (
                    <td key={c.indicator_id} className={`num ${c.vs_peers === null ? "" : c.vs_peers ? "good" : "bad"}`}
                      title={c.peers === null ? "No peer figure for these years" : `Peers: ${sign(c.peers, c.how)}${formatValue(c.peers, f.unit, f.decimals ?? 1)}`}>
                      {c.value === null ? <span className="muted">–</span> : `${sign(c.value, c.how)}${formatValue(c.value, f.unit, f.decimals ?? 1)}`}
                    </td>
                  );
                })}
                <td className="num">{t.of ? <>{t.better_of} <span className="muted">of {t.of}</span></> : <span className="muted">–</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {terms.length > list.length && <p><button onClick={() => setAll(true)}>Show all {terms.length}</button></p>}
      <p className="caption">
        Peers: {peerNames}, over the same years. Green went better than the peers did, red worse. Leaders inherit
        their economies and the world moves them more than they move it: this shows what happened on their watch,
        not what they caused. Terms back to back for the same person are joined.
      </p>
    </div>
  );
}
