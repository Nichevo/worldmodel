"use client";

import Link from "next/link";
import { Fragment, useEffect, useMemo, useState } from "react";
import CardAsk from "@/components/CardAsk";
import Grid from "@/components/Grid";
import { useKeys } from "@/components/PageLook";
import { openAsk } from "@/lib/ai";
import { api, type CauseKey, type LabourAgreement, type PortCauses, type StrikeWatch } from "@/lib/api";
import { cssVar } from "@/lib/colors";
import { useEntityNames } from "@/lib/flags";
import { weeksText } from "@/lib/pressure";
import { useRows } from "@/lib/rows";
import { pred } from "@/lib/predictions";
import { dayText } from "@/lib/format";
import EntityName from "@/components/EntityName";

// Transport > Port pressure > Lost calls by cause, and Transport > Strike watch. Causes are what
// coincided with a short week (port_cause_weeks, made by the build), not proof; the strike chance
// is a rule of thumb from the agreement's end, how the last round went and signs so far.

const ask = (title: string, label: string, text: string) => openAsk({ title, parts: [{ key: title, kind: "data", label, text }] });
const CAUSE_ORDER: CauseKey[] = ["strike", "storm", "weather", "holiday", "none"];
const CAUSE_NAME: Record<CauseKey, string> = { strike: "Strike or lockout", storm: "Storm, quake or flood", weather: "Gales, swell or heavy rain",
  holiday: "Public holidays", none: "Not explained" };
const CAUSE_COLOUR: Record<CauseKey, string> = { strike: "--series-8", storm: "--series-7", weather: "--series-3", holiday: "--series-4", none: "--ink-2" };
const LEVEL_TONE = { low: "tone-good", medium: "", high: "tone-bad" } as const;
const pc = (v: number | null | undefined, d = 1) => (v == null ? "" : `${v.toFixed(d)}%`);
const daysOff = (n: number | null) => (n == null ? "end not found" : n < 0 ? `ended ${Math.abs(n)} days ago` : n < 60 ? `${n} days` : n < 730 ? `${Math.round(n / 30.4)} months` : `${(n / 365.25).toFixed(1)} years`);

export function CausesCard({ focus }: { focus?: string }) {
  const [years, setYears] = useState(3);
  const [scope, setScope] = useState<"busiest" | "keys">("busiest");
  const keys = useKeys().split(",");
  const name = useEntityNames();
  const [d, setD] = useState<PortCauses | null>(null);
  useEffect(() => {
    api.portCauses({ years }).then(setD).catch(() => setD(null));
  }, [years]);
  const [mine, setMine] = useState<PortCauses | null>(null);
  useEffect(() => {
    if (!focus) { setMine(null); return; }
    api.portCauses({ ports: [focus], years }).then(setMine).catch(() => setMine(null));
  }, [focus, years]);
  const rows = useMemo(() => {
    const all = [...(mine?.ports ?? []), ...(d?.ports ?? []).filter((p) => p.id !== focus)];
    return scope === "keys" ? all.filter((p) => p.id === focus || (p.entity_id && keys.includes(p.entity_id))) : all;
  }, [d, mine, focus, scope, keys]);
  const { rows: seen, more } = useRows(rows, { step: 12, what: "ports", again: `${scope}|${years}` });
  if (!d) return null;
  if (!d.ports.length && !mine?.ports.length) return (
    <div className="card"><h3>Lost ship calls by cause</h3>
      <p className="small muted">Not worked out yet. After <code>.\update.bat</code>, <code>.\refresh.bat</code> fetches port weather from Open-Meteo (about 55 port-years a refresh,
        so the first fill back to 2019 takes about two weeks) and the build tags each port&apos;s weeks with strikes, storms, gales and holidays.</p></div>);
  const top = Math.max(1, ...rows.map((r) => CAUSE_ORDER.reduce((s, c) => s + (r.by[c] ?? 0), 0)));
  return (
    <div className="hits">
      <div className="card">
        <div className="card-head"><h3>Ship calls lost, by what was going on that week</h3>
          <CardAsk onAsk={() => ask("Lost ship calls by cause", "Port, share of normal calls lost to strikes, storms, weather, holidays, not explained",
            rows.map((r) => `${r.name} (${r.entity_id ? name(r.entity_id) : ""})\t${CAUSE_ORDER.map((c) => `${c} ${r.by[c] ?? 0}%`).join(", ")}`).join("\n"))} /></div>
        <div className="chips-row small">
          <label>Ports <select value={scope} onChange={(e) => setScope(e.target.value as "busiest" | "keys")}>
            <option value="busiest">Busiest with weather kept</option><option value="keys">Your key countries</option></select></label>
          <label>Over the last <select value={years} onChange={(e) => setYears(Number(e.target.value))}>
            {[1, 2, 3, 5].map((y) => <option key={y} value={y}>{y} year{y > 1 ? "s" : ""}</option>)}</select></label>
          <span className="legend-row" style={{ display: "inline-flex", flexWrap: "wrap", gap: 12 }}>{CAUSE_ORDER.map((c) => (
            <span key={c} className="small" style={{ whiteSpace: "nowrap" }}><span className="swatch" style={{ background: cssVar(CAUSE_COLOUR[c]), opacity: c === "none" ? 0.45 : 1, display: "inline-block", width: 10, height: 10, marginRight: 4 }} />{CAUSE_NAME[c]}</span>))}</span>
        </div>
        {rows.length ? (
          <table className="small causes"><thead><tr><th>Port</th><th>Calls lost, as a share of normal</th><th className="num">Lost</th><th className="num">Strike days</th><th className="num">Gale days</th></tr></thead>
            <tbody>{seen.map((r) => (
              <tr key={r.id} className={r.id === focus ? "on" : ""}>
                <td><Link href={`/transport?tab=pressure&place=port:${encodeURIComponent(r.id)}`}>{r.name}</Link> {r.entity_id ? <span className="muted">{name(r.entity_id)}</span> : null}
                  {!r.weather ? <span className="muted" title="No weather kept for this port yet"> (no weather yet)</span> : null}</td>
                <td style={{ minWidth: 220 }}><span style={{ display: "flex", height: 12, background: "var(--border)", borderRadius: 2, overflow: "hidden" }}>
                  {CAUSE_ORDER.map((c) => (r.by[c] ?? 0) > 0 ? <span key={c} title={`${CAUSE_NAME[c]}: ${pc(r.by[c], 2)}`}
                    style={{ width: `${(100 * (r.by[c] ?? 0)) / top}%`, background: cssVar(CAUSE_COLOUR[c]), opacity: c === "none" ? 0.45 : 1 }} /> : null)}</span></td>
                <td className="num">{pc(r.lost_pct)}</td><td className="num">{r.days.strike || ""}</td><td className="num">{r.days.wind + r.days.swell || ""}</td></tr>))}</tbody></table>
        ) : <p className="small muted">No ports for this choice.</p>}
        {more}
        <p className="caption">Each week a port had fewer calls than normal (IMF PortWatch) is put down to the first of: a strike or lockout there, a storm, quake or flood PortWatch
          tracked, a day of gusts of 60 km/h or more, waves of 4 m or more or 50 mm of rain (Open-Meteo, ERA5), or a national public holiday; else not explained.
          The longest bar is the port that lost most. What coincided, not proof of cause: ordinary ups and downs land in every week too.</p>
      </div>
      <CostTable d={d} />
    </div>
  );
}

function CostTable({ d }: { d: PortCauses }) {
  const c = d.costs;
  return (
    <div className="card">
      <div className="card-head"><h3>What one day of each usually costs a port</h3>
        <CardAsk onAsk={() => ask("What a day of each cause costs", "Cause, weeks, share of a day's calls lost, days to recover",
          c.rows.map((r) => `${r.name}\t${r.weeks}\t${r.per_day_pct ?? ""}%\t${r.recover_days ?? ""}`).join("\n"))} /></div>
      <table className="small fits"><thead><tr><th>Cause</th><th className="num">Weeks with only this</th><th className="num">A day&apos;s calls lost</th>
        <th className="num">Typical worst week</th><th className="num">Typical time back</th></tr></thead>
        <tbody>{c.rows.map((r) => (
          <tr key={r.cause}><td>{r.name}</td><td className="num">{r.weeks || ""}</td>
            <td className="num">{r.per_day_pct == null ? "too few" : pc(r.per_day_pct, 0)}</td>
            <td className="num">{r.worst_pct == null ? "" : pc(r.worst_pct, 0)}</td>
            <td className="num">{r.recover_days == null ? "" : weeksText(r.recover_days)}</td></tr>))}</tbody></table>
      <p className="caption">From weeks at ports with 20 or more calls where only one cause applied: the share of normal calls lost, spread over the days it lasted
        (the median; a whole day lost is 100%). An ordinary week with nothing going on is {c.ordinary_pct == null ? "not known yet" : `${pc(c.ordinary_pct)} short`} on average anyway,
        so a small figure here can be noise. Worst week and time back are from the clear hits (strikes from the list and ACLED, storms from PortWatch).</p>
    </div>
  );
}

function Chance({ a }: { a: LabourAgreement }) {
  return <span className={`pill ${LEVEL_TONE[a.level]}`} title={a.why.join("\n")}>{a.level} · {Math.round(a.chance * 100)}%</span>;
}

export function StrikeWatchView() {
  const [d, setD] = useState<StrikeWatch | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [logged, setLogged] = useState<Record<string, string>>({});
  const [country, setCountry] = useState("");
  const name = useEntityNames();
  useEffect(() => { api.strikeWatch().then(setD).catch(() => setD(null)); }, []);
  const countries = useMemo(() => [...new Set((d?.agreements ?? []).map((a) => a.country))].sort(), [d]);
  if (!d) return <p className="muted">Loading…</p>;
  const shown = d.agreements.filter((a) => !country || a.country === country);
  const log = (a: LabourAgreement) => {
    const end = a.end ? new Date(a.end) : new Date(Date.now() + 365 * 864e5);
    const due = new Date(Math.max(end.getTime(), Date.now()) + 182 * 864e5).toISOString().slice(0, 10);
    pred.add({ question: `Will there be a port strike or lockout under the ${a.name} by ${due}?`, kind: "binary", who_kind: "app",
      who: "Worldmodel (strike watch)", chance: a.chance, due, category: "economy", entity: a.country, strike_key: a.id,
      why: a.why.join("; ") })
      .then(() => setLogged((x) => ({ ...x, [a.id]: "Logged" }))).catch((e) => setLogged((x) => ({ ...x, [a.id]: String(e).slice(0, 80) })));
  };
  return (
    <Grid className="two">
      <div className="card" style={{ gridColumn: "1 / -1" }}>
        <div className="card-head"><span className="small ink-2">Port labour agreements, soonest ending first</span>
          <CardAsk onAsk={() => ask("Port labour agreements", "Agreement, country, ends, status, strike chance, reasons",
            shown.map((a) => `${a.name}\t${name(a.country)}\t${a.end ? dayText(a.end) : "end not found"}\t${a.status_name}\t${Math.round(a.chance * 100)}%\t${a.why.join("; ")}`).join("\n"))} /></div>
        <div className="chips-row small">
          <label>Country <select value={country} onChange={(e) => setCountry(e.target.value)}><option value="">All</option>
            {[...countries].sort((a, b) => name(a).localeCompare(name(b))).map((c) => <option key={c} value={c}>{name(c)}</option>)}</select></label>
          <span className="muted">{d.past_struck} of the {d.past_rounds} past rounds kept here ended in a strike or lockout.</span>
        </div>
        <table className="small"><thead><tr><th>Agreement</th><th>Ports</th><th>Ends</th><th>Where it stands</th><th>Strike chance</th><th /></tr></thead>
          <tbody>{shown.map((a) => (
            <Fragment key={a.id}>
              <tr style={{ cursor: "pointer" }} onClick={() => setOpen(open === a.id ? null : a.id)} className={open === a.id ? "on" : ""}>
                <td><b>{a.name}</b> <span className="muted"><EntityName id={a.country} /></span></td>
                <td>{a.ports.slice(0, 4).join(", ")}{a.ports.length > 4 ? ` and ${a.ports.length - 4} more` : ""}</td>
                <td className="mono">{a.end ? <>{dayText(a.end)} <span className="muted">({daysOff(a.days_to_end)})</span></> : <span className="muted">not found</span>}</td>
                <td>{a.status_name}{a.signals.recent_strikes ? <span className="tone-bad"> · struck lately</span> : a.signals.protests ? <span> · {a.signals.protests} protest{a.signals.protests > 1 ? "s" : ""}</span> : null}</td>
                <td><Chance a={a} /></td>
                <td style={{ whiteSpace: "nowrap" }}><button className="link" onClick={(e) => { e.stopPropagation(); log(a); }} disabled={!!logged[a.id]}>{logged[a.id] ?? "Log this call"}</button></td>
              </tr>
              {open === a.id ? (
                <tr><td colSpan={6}>
                  <div className="small" style={{ display: "grid", gap: 4 }}>
                    <span>{a.employer} and {a.union}.</span>
                    <span>Why {Math.round(a.chance * 100)}%: {a.why.join("; ")}.</span>
                    <span>Past rounds: {a.past.length ? a.past.map((x) => `${x.ended.slice(0, 4)} ${x.strike ? "strike" : "no strike"}${x.note ? ` (${x.note})` : ""}`).join(", ") : "none kept"}.</span>
                    {a.missing_ports.length ? <span className="muted">Not matched to a PortWatch port, so not watched for strikes: {a.missing_ports.join(", ")}.</span> : null}
                    <span>{a.ref ? <a href={a.ref} target="_blank" rel="noreferrer">Source</a> : null}{a.ref && (a.search || !a.end) ? " · " : null}
                      {a.search ? <a href={a.search} target="_blank" rel="noreferrer">{a.end ? "Check for news" : "Find when it ends"}</a> : null}</span>
                  </div></td></tr>) : null}
            </Fragment>))}</tbody></table>
        <p className="caption">Agreements are typed in from news and union and employer notices (contract port_labour.yaml); add one or fill in an end date there.
          The strike chance is a rule of thumb, not a model: 15% to start; +15% if the last round ended in a strike; +10% while bargaining, +20% after a strike ballot,
          +35% after a strike notice; +5% if the agreement has run out; +15% if port workers struck at its ports in the last 90 days, else +10% for protests near them (ACLED);
          halved when the end is more than two years off; at most 85%. Low is under 20%, medium under 40%. Log this call puts it in your log (Forecasts) so it gets scored:
          it settles yes when a strike at those ports is kept, no six months after the end.</p>
      </div>
      <div className="card" style={{ gridColumn: "1 / -1" }}>
        <div className="card-head"><span className="small ink-2">Past port strikes and what they cost</span>
          <CardAsk onAsk={() => ask("Past port strikes", "Strike, dates, ports, calls lost, worst week, days back",
            d.strikes.map((s) => `${s.title}\t${dayText(s.start_date)} to ${dayText(s.end_date)}\t${s.ports.join(", ")}\t${s.lost_calls ?? ""}\t${s.worst_pct ?? ""}%\t${s.recover_days ?? ""}`).join("\n"))} /></div>
        {d.strikes.length ? (
          <div style={{ overflowX: "auto", maxHeight: 520 }}>
            <table className="small"><thead><tr><th>Strike</th><th>Dates</th><th>Ports</th><th className="num">Calls lost</th><th className="num">Worst week</th><th className="num">Back in</th></tr></thead>
              <tbody>{d.strikes.map((s) => (
                <tr key={s.strike_id}><td>{s.ref ? <a href={s.ref} target="_blank" rel="noreferrer">{s.title}</a> : s.title}
                  {s.origin === "acled" ? <span className="muted"> (ACLED)</span> : null}</td>
                  <td className="mono">{dayText(s.start_date)}{s.end_date !== s.start_date ? ` to ${dayText(s.end_date)}` : ""}{s.approx ? <span className="muted"> about</span> : null}</td>
                  <td>{s.ports.join(", ")}</td><td className="num">{s.lost_calls == null ? "" : Math.max(0, s.lost_calls).toLocaleString()}</td>
                  <td className={`num ${s.worst_pct != null && s.worst_pct <= -10 ? "tone-bad" : ""}`}>{s.worst_pct == null ? "" : `${s.worst_pct > 0 ? "+" : ""}${s.worst_pct}%`}</td>
                  <td className="num">{s.recover_days == null ? "" : `${s.recover_days} d`}</td></tr>))}</tbody></table>
          </div>
        ) : <p className="small muted">No strikes matched to ports yet: a refresh and rebuild matches the typed-in strikes to PortWatch ports (and ACLED&apos;s, if that source is on).</p>}
        <p className="caption">Big strikes and lockouts since 2019 are typed in (dates marked about are known only roughly); smaller ones come from ACLED where port workers
          stopped work within 20 km of a port. Calls lost and recovery are measured like a storm, against the eight weeks before.</p>
      </div>
    </Grid>
  );
}
