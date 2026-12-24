"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import Grid from "@/components/Grid";
import Help from "@/components/Help";
import { Spark } from "@/components/EconomyNowCard";
import { openHistory, useHoverPreview } from "@/components/HistoryPopup";
import { api, type MarketRow, type Markets } from "@/lib/api";

// The Markets tab (Sectors): bond yields, currencies, share prices and main commodities in one
// place, each with today's level, the change on the week, month and year, and a one-year line.

function level(r: MarketRow): string {
  const d = r.decimals ?? 2;
  const v = r.value.toLocaleString(undefined, { minimumFractionDigits: Math.min(d, 4), maximumFractionDigits: Math.min(d, 4) });
  return r.unit.startsWith("%") ? `${v}%` : v;
}

function chg(v: number | null, kind: "pt" | "pct"): { text: string; style: React.CSSProperties } {
  if (v == null) return { text: "–", style: { color: "var(--ink-3)" } };
  const s = v > 0 ? "+" : v < 0 ? "−" : "";
  const n = Math.abs(v);
  return { text: kind === "pct" ? `${s}${n.toFixed(1)}%` : `${s}${n.toFixed(2)}`,
    style: { color: v > 0 ? "var(--pos, #174a9c)" : v < 0 ? "var(--neg, #a8460a)" : undefined } };
}

const DAY = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });

export default function MarketsBoard() {
  const [d, setD] = useState<Markets | null>(null);
  const [error, setError] = useState<string | null>(null);
  const hover = useHoverPreview();
  useEffect(() => { api.economyMarkets().then(setD).catch((e) => setError(String(e.message || e))); }, []);
  if (error) return <p className="error">{error}</p>;
  if (!d) return <p className="muted">Loading…</p>;
  const empty = d.groups.every((g) => !g.rows.length);
  return (
    <>
      <div className="card">
        <div className="card-head"><h3>Latest, and how far each has moved <Help note="markets" /></h3><Link className="small" href="/currencies">Every currency</Link></div>
        {empty ? <p className="muted">No market figures stored yet. They come from FRED (daily), the ECB and Fed exchange rates, the OECD (monthly) and the World Bank Pink Sheet during <code>.\refresh.bat</code>.</p> : (
          <Grid className="two">
            {d.groups.filter((g) => g.rows.length).map((g) => (
              <div key={g.name}>
                <h4 style={{ margin: "4px 0" }}>{g.name}</h4>
                <table className="small sx-table">
                  <thead><tr><th></th><th className="c">Latest</th><th className="c">Week</th><th className="c">Month</th><th className="c">Year</th><th>Last year</th></tr></thead>
                  <tbody>{g.rows.map((r) => {
                    const w = chg(r.week, g.change), m = chg(r.month, g.change), y = chg(r.year, g.change);
                    return (
                      <tr key={r.label} className={r.stale ? "muted" : ""}>
                        <td><Link href={`/indicator/${r.indicator_id}`}>{r.label}</Link></td>
                        <td className="c" title={`${r.freq === "D" ? DAY(r.date) : r.period} · ${r.source}`}><b>{level(r)}</b>
                          <div className="muted" style={{ fontSize: 11 }}>{r.freq === "D" ? DAY(r.date) : r.period}</div></td>
                        <td className="c" style={w.style}>{w.text}</td><td className="c" style={m.style}>{m.text}</td><td className="c" style={y.style}>{y.text}</td>
                        <td style={{ cursor: "pointer" }} title="Whole history" {...hover.bind(r.spark, r.label)}
                          onClick={() => openHistory({ indicator: r.indicator_id, entity: r.entity_id, name: r.label, label: r.label, unit: r.unit,
                            decimals: r.decimals, source: r.source })}><Spark points={r.spark} width={96} height={20} /></td>
                      </tr>
                    );
                  })}</tbody>
                </table>
                <p className="caption">{g.note} {g.change === "pt" ? "Changes in percentage points." : "Changes in per cent."}</p>
              </div>
            ))}
          </Grid>
        )}
      </div>
      {hover.el}
    </>
  );
}
