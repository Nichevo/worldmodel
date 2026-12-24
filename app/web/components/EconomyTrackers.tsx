"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import ChartCard from "@/components/ChartCard";
import CommodityLinksCard from "@/components/CommodityLinksCard";
import { Spark } from "@/components/EconomyNowCard";
import Grid, { Guarded } from "@/components/Grid";
import { indicatorsById, openHistory } from "@/components/HistoryPopup";
import { api, type CentralBanks, type EconCycles, type EconRevisions, type Indicator } from "@/lib/api";
import { periodWords } from "@/lib/period";
import { KEY_COUNTRIES } from "@/lib/topics";

// Economy hub trackers: Central banks, Cycles and Trade tabs, and the Revisions card on a country's
// economy page. Every number opens the history pop-up.

const DAY = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
const signed = (v: number | null | undefined, d = 2) => v == null ? "–" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(d)}`;
const tone = (v: number | null | undefined, goodDown = true) => ({ color: v == null || v === 0 ? undefined
  : (v < 0) === goodDown ? "var(--pos, #174a9c)" : "var(--neg, #a8460a)" });

export function CentralBanksTab() {
  const [d, setD] = useState<CentralBanks | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [sort, setSort] = useState<"name" | "rate" | "real" | "next">("name");
  useEffect(() => { api.economyCentralBanks().then(setD).catch((e) => setErr(String(e.message || e))); }, []);
  const banks = useMemo(() => {
    const b = [...(d?.banks ?? [])];
    if (sort === "rate") b.sort((x, y) => y.rate - x.rate);
    if (sort === "real") b.sort((x, y) => (y.real_rate ?? -99) - (x.real_rate ?? -99));
    if (sort === "next") b.sort((x, y) => (x.next?.date ?? "9999").localeCompare(y.next?.date ?? "9999"));
    return b;
  }, [d, sort]);
  if (err) return <p className="error">{err}</p>;
  if (!d) return <p className="muted">Loading…</p>;
  const last = d.moves.slice(-120);
  const top = Math.max(1, ...last.map((m) => Math.max(m[1], m[2])));
  return (
    <Guarded>
      <div className="card">
        <h3>Cutting and raising, worldwide</h3>
        {!last.length ? <p className="small muted">No BIS policy rates stored yet; run <code>.\refresh.bat</code>.</p> : (
          <svg width="100%" height="140" viewBox={`0 0 ${last.length * 6} 140`} preserveAspectRatio="none" role="img"
            aria-label="Central banks raising (up, orange) and cutting (down, blue) each month">
            <line x1={0} x2={last.length * 6} y1={70} y2={70} stroke="var(--axis, #999)" strokeWidth={0.5} />
            {last.map(([m, cut, raised], i) => (
              <g key={m}>
                <title>{`${periodWords(m)}: ${raised} raised, ${cut} cut`}</title>
                {raised > 0 && <rect x={i * 6} width={5} y={70 - (raised / top) * 66} height={(raised / top) * 66} fill="#d67828" />}
                {cut > 0 && <rect x={i * 6} width={5} y={70} height={(cut / top) * 66} fill="#1f5fbf" />}
              </g>))}
          </svg>
        )}
        {last.length > 0 && <p className="caption">Each month from {periodWords(last[0][0])}: banks that raised (orange, up) and cut (blue, down). From the BIS policy rates.</p>}
      </div>
      <div className="card" style={{ overflowX: "auto" }}>
        <div className="card-head"><h3>Every central bank</h3>
          <span className="seg small" role="group" aria-label="Sort">
            {([["name", "By name"], ["rate", "By rate"], ["real", "By real rate"], ["next", "Next decision"]] as const).map(([k, l]) =>
              <button key={k} className={sort === k ? "on" : ""} onClick={() => setSort(k)}>{l}</button>)}
          </span></div>
        <table className="summary-table small">
          <thead><tr><th>Bank</th><th className="num">Rate</th><th>Last move</th><th className="num">On a year</th><th className="num">Inflation</th>
            <th className="num" title="Policy rate less the latest inflation">Real rate</th><th>Next decision</th></tr></thead>
          <tbody>{!banks.length && <tr><td colSpan={7} className="muted">No central bank rates from the last six months.</td></tr>}
            {banks.map((b) => (
            <tr key={b.entity_id}>
              <td><Link href={`/economy/${b.entity_id}`}>{b.name}</Link></td>
              <td className="num" style={{ cursor: "pointer" }} onClick={() => openHistory({ indicator: "bis_policy_rate_m", entity: b.entity_id, name: b.name, label: "Policy rate" })}>
                <b>{b.rate.toFixed(2)}%</b></td>
              <td>{b.last_move ? <><span style={tone(b.last_move.change)}>{signed(b.last_move.change)}</span> <span className="muted">{periodWords(b.last_move.month)}</span></> : "–"}</td>
              <td className="num" style={tone(b.year_change)}>{signed(b.year_change)}</td>
              <td className="num muted">{b.inflation != null ? `${b.inflation.toFixed(1)}%` : "–"}</td>
              <td className="num">{signed(b.real_rate)}</td>
              <td className="muted">{b.next ? `${DAY(b.next.date)}${b.next.estimated ? "?" : ""}` : ""}</td>
            </tr>))}</tbody>
        </table>
        <p className="caption">Decision dates come from the release calendar (typed in; &quot;?&quot; marks an estimated date). The full calendar is in{" "}
          <Link href="/outlook?tab=calendar">Forecasts &gt; Release calendar</Link>.</p>
      </div>
    </Guarded>
  );
}

const PHASES = [["expansion", "Expansion", "above trend, rising"], ["slowdown", "Slowdown", "above trend, falling"],
  ["contraction", "Contraction", "below trend, falling"], ["recovery", "Recovery", "below trend, rising"]] as const;

export function CyclesTab() {
  const [d, setD] = useState<EconCycles | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api.economyCycles().then(setD).catch((e) => setErr(String(e.message || e))); }, []);
  if (err) return <p className="error">{err}</p>;
  if (!d) return <p className="muted">Loading…</p>;
  return (
    <Guarded>
      <div className="card">
        <h3>Cycle clock (OECD leading indicators)</h3>
        {!d.clock.length ? <p className="small muted">No leading indicators stored yet (Settings › Outlook).</p> : (
          <Grid className="two">
            {PHASES.map(([k, label, note]) => {
              const here = d.clock.filter((c) => c.phase === k);
              return (
                <div key={k}>
                  <h4 style={{ margin: "4px 0" }}>{label} <span className="small muted">({note}) · {here.length}</span></h4>
                  <div className="small">{here.map((c, i) => <span key={c.entity_id}>{i ? ", " : ""}<button className="link"
                    onClick={() => openHistory({ indicator: "oecd_cli", entity: c.entity_id, name: c.name, label: "Leading indicator" })}
                    title={`${c.level} in ${periodWords(c.month)}, ${c.change_3m >= 0 ? "+" : ""}${c.change_3m} in three months`}>{c.name}</button></span>)}</div>
                </div>
              );
            })}
          </Grid>
        )}
        <p className="caption">100 is the long-run trend. Rising or falling over three months. What comes next: <Link href="/outlook?tab=recession">Recession odds</Link> and <Link href="/outlook?tab=nowcasts">Nowcasts</Link>.</p>
      </div>
      <div className="card" style={{ overflowX: "auto" }}>
        <h3>Yield curves: 10-year bond less 3-month rate</h3>
        {!d.curves.length ? <p className="small muted">No bond yields and short rates stored for the same countries yet.</p> : (
          <table className="summary-table small">
            <thead><tr><th>Country</th><th className="num">Gap</th><th>For</th><th className="num">Months inverted, last 2 years</th><th>Three years</th></tr></thead>
            <tbody>{d.curves.map((c) => (
              <tr key={c.entity_id}>
                <td><Link href={`/economy/${c.entity_id}`}>{c.name}</Link></td>
                <td className="num" style={{ color: c.inverted ? "var(--neg, #a8460a)" : undefined }}><b>{signed(c.spread)}</b>{c.inverted ? ` · inverted ${c.run} mo` : ""}</td>
                <td className="muted">{periodWords(c.month)}</td>
                <td className="num">{c.months_inverted_2y}</td>
                <td><Spark points={c.points} width={140} height={22} /></td>
              </tr>))}</tbody>
          </table>
        )}
        <p className="caption">A negative gap (inverted curve) has come before most US recessions. Monthly OECD rates.</p>
      </div>
    </Guarded>
  );
}

const TRADE = ["m_exports_usd", "m_imports_usd", "m_trade_balance_usd"];

export function TradeTab() {
  const [entity, setEntity] = useState(KEY_COUNTRIES[0]);
  const [inds, setInds] = useState<Map<string, Indicator> | null>(null);
  useEffect(() => { indicatorsById().then(setInds).catch(() => setInds(new Map())); }, []);
  const year = new Date().getFullYear();
  return (
    <Guarded>
      <div className="chips-row">
        {KEY_COUNTRIES.map((k) => <button key={k.id} className={`chip${entity.id === k.id ? " on" : ""}`} onClick={() => setEntity(k)}>{k.name}</button>)}
        <span className="small muted">More on <Link href={`/economy/${entity.id}`}>{entity.name}&apos;s economy page</Link>, with its <Link href={`/entity/${entity.id}#flows`}>flows in and out</Link>. Any country has both.</span>
      </div>
      <Grid className="two">
        {TRADE.map((id) => { const ind = inds?.get(id); return ind
          ? <ChartCard key={`${id}-${entity.id}`} indicator={ind} entities={[entity]} start={year - 6} height={240} />
          : <p key={id} className="small muted">{inds ? `No monthly trade figures loaded yet (${id}); a refresh brings them.` : "Loading…"}</p>; })}
      </Grid>
      <CommodityLinksCard entity={entity.id} name={entity.name} />
    </Guarded>
  );
}

export function RevisionsCard({ entity, name }: { entity: string; name: string }) {
  const [d, setD] = useState<EconRevisions | null>(null);
  useEffect(() => { api.economyRevisions(entity).then(setD).catch(() => setD(null)); }, [entity]);
  if (!d || !d.figures.length) return null;
  return (
    <div className="card" id="revisions">
      <h3>Figures as first published</h3>
      <Grid className="two">
        {d.figures.map((f) => (
          <div key={f.figure}>
            <h4 style={{ margin: "4px 0" }}>{f.label}</h4>
            <table className="summary-table small">
              <thead><tr><th>For</th><th className="num">First</th><th className="num">Now</th><th className="num">Revised by</th></tr></thead>
              <tbody>{f.rows.slice(-8).map((r) => (
                <tr key={r.period}><td className="muted">{periodWords(r.period)}</td><td className="num">{r.first.toFixed(1)}</td>
                  <td className="num"><b>{r.now.toFixed(1)}</b></td><td className="num">{r.releases > 1 ? signed(r.now - r.first, 1) : ""}</td></tr>))}</tbody>
            </table>
            <p className="caption">{f.revised ? `${f.revised} of ${f.rows.length} revised, by ${f.mean_abs} on average.` : "No revisions seen yet."}</p>
          </div>
        ))}
      </Grid>
      <p className="caption">From every copy of {name}&apos;s figures the app has downloaded; the record grows with each refresh.</p>
    </div>
  );
}
