"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import CardAsk from "@/components/CardAsk";
import ResearchNote from "@/components/ResearchNote";
import { openAsk } from "@/lib/ai";
import { pressuresApi, scoreColor, type PressureCountry } from "@/lib/pressures";

// One country: a strip per pressure, month by month (grey = usual, amber to red = well above its usual), over deaths
// in fighting, so what came before fighting can be seen; a lag picker shifts the deaths back to line them up. Its
// conditions now, the pressures high now, and how fighting went there after months with 3 or more pressures high.
// On Wars > What comes before fighting and as the country page's "Pressures and fighting" card.

const SPANS: [number, string][] = [[60, "5 years"], [120, "10 years"], [240, "20 years"], [432, "Since 1989"]];

export function PressuresBody({ entity, compact = false }: { entity: string; compact?: boolean }) {
  const [months, setMonths] = useState(compact ? 120 : 240);
  const [lag, setLag] = useState(0);
  const [d, setD] = useState<PressureCountry | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setErr(null);
    pressuresApi.country(entity, months).then((x) => live && setD(x)).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [entity, months]);
  const deaths = useMemo(() => {
    if (!d) return [];
    // lag: deaths k months later are drawn under month k, so a pressure and the fighting it came before line up
    return d.deaths.map((_, i) => d.deaths[i + lag] ?? null);
  }, [d, lag]);
  if (err) return <p className="muted small">{err.includes("404") ? "Pressures are switched off, or this is not a country." : err}</p>;
  if (!d) return <p className="muted small">Loading…</p>;
  if (!d.strips.length) return <p className="muted small">No pressures scored for {d.name} yet. Run <code>.\refresh.bat</code> after adding sources (Settings &gt; What comes before fighting).</p>;
  const top = Math.max(1, ...deaths.map((v) => v ?? 0));
  const n = d.months.length;
  const label = (i: number) => d.months[i];
  const ticks = [0, Math.floor(n / 2), n - 1];
  return (
    <div className="small">
      <div className="chips-row" style={{ gap: 8, marginBottom: 6 }}>
        <span className="seg" role="group" aria-label="Span">{SPANS.map(([m, t]) => (
          <button key={m} className={months === m ? "on" : ""} aria-pressed={months === m} onClick={() => setMonths(m)}>{t}</button>))}</span>
        <label>Deaths shifted back{" "}
          <select value={lag} onChange={(e) => setLag(+e.target.value)} aria-label="Line up deaths this many months later">
            {[0, 1, 3, 6, 12].map((l) => <option key={l} value={l}>{l ? `${l} month${l > 1 ? "s" : ""}` : "none"}</option>)}
          </select></label>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "minmax(110px, 170px) 1fr", gap: "2px 8px", alignItems: "center" }}>
        {d.strips.map((s) => (
          <div key={s.id} style={{ display: "contents" }}>
            <span title={s.label} style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{s.label}</span>
            <div style={{ display: "flex", height: 10 }} aria-label={`${s.label} by month`}>
              {s.scores.map((v, i) => <i key={i} title={`${label(i)}: ${v == null ? "no figure" : v.toFixed(1)}`}
                style={{ flex: 1, minWidth: 0, background: scoreColor(v) }} />)}
            </div>
          </div>
        ))}
        <b>Deaths in fighting{lag ? ` (${lag} mo later)` : ""}</b>
        <div style={{ display: "flex", height: 40, alignItems: "flex-end" }} aria-label="Deaths in fighting by month">
          {deaths.map((v, i) => <i key={i} title={`${label(i + lag) ?? label(i)}: ${v == null ? "no record" : Math.round(v).toLocaleString()} deaths`}
            style={{ flex: 1, minWidth: 0, height: v ? `${Math.max(4, 100 * Math.log1p(v) / Math.log1p(top))}%` : 0, background: "var(--ink-2, #555)" }} />)}
        </div>
        <span />
        <div className="muted" style={{ display: "flex", justifyContent: "space-between" }}>{ticks.map((i) => <span key={i}>{label(i)}</span>)}</div>
      </div>
      <p className="muted" style={{ margin: "4px 0" }}>
        <i className="dot" style={{ background: scoreColor(0) }} /> usual or below{" "}
        <i className="dot" style={{ background: scoreColor(1) }} /> above{" "}
        <i className="dot" style={{ background: scoreColor(2) }} /> high (well above its usual){" "}
        <i className="dot" style={{ background: scoreColor(3) }} /> very high. Deaths on a log scale.
      </p>
      {d.now.length > 0 && <p style={{ margin: "4px 0" }}><b>High now:</b> {d.now.map((p, i) => <span key={p.id}>{i ? ", " : ""}{p.label.toLowerCase()} ({p.shown})</span>)}</p>}
      {d.own && <p style={{ margin: "4px 0" }}>{d.own.text}</p>}
      {!compact && (
        <table className="small" style={{ marginTop: 6 }}>
          <thead><tr><th>Condition</th><th style={{ textAlign: "right" }}>Now</th><th>Riskier when</th><th /></tr></thead>
          <tbody>{d.conditions.map((c) => (
            <tr key={c.id}><td>{c.label}</td>
              <td style={{ textAlign: "right", fontWeight: c.holds ? 600 : 400 }}>{c.value == null ? "–" : `${c.value.toLocaleString(undefined, { maximumFractionDigits: c.value >= 100 ? 0 : 1 })}${c.unit === "%" ? "%" : ""}`}</td>
              <td className="muted">{c.risky === "high" ? "above" : "below"} {c.split.toLocaleString()}{c.unit === "%" ? "%" : ` ${c.unit}`}</td>
              <td><ResearchNote at={`condition.${c.id}`} /></td></tr>))}</tbody>
        </table>
      )}
    </div>
  );
}

export default function PressuresCard({ entity, name }: { entity: string; name: string }) {
  const title = `Pressures and fighting: ${name}`;
  return (
    <div className="card">
      <div className="card-head"><h3>{title}</h3>
        <CardAsk onAsk={() => openAsk({ title, entity, parts: [{ key: "about", kind: "description", label: "What the card shows",
          text: "Sixteen pressures (drought, heat, floods, quakes, food and fuel prices, export prices, recession, inflation, young people out of work, refugees, fighting next door, elections, coups, protests), each scored by month against the country's own usual, over deaths in fighting. Which came before fighting, and do studies agree?" }] })} /></div>
      <PressuresBody entity={entity} compact />
      <p className="caption">Each strip is scored against {name}&apos;s own usual, so a grey month is ordinary for it, not calm.{" "}
        <Link href={`/wars?tab=pressures&country=${entity}`}>Every country, the league table and the watch list →</Link></p>
    </div>
  );
}
