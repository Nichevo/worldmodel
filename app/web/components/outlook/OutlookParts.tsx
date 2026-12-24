"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import CardAsk from "@/components/CardAsk";
import EChart from "@/components/EChart";
import Flag from "@/components/Flag";
import ResearchNote from "@/components/ResearchNote";
import { api } from "@/lib/api";
import { openAsk } from "@/lib/ai";
import {
  type Attention, type Jump, type Jumps, type Calendar, type Nowcast, type Odds, type OddsReply, MODEL_NAMES, fmtPct, oddsOption, oddsTone,
  oddsWord, outlookApi, trackOption, viewsOption,
} from "@/lib/outlook";
import { dayText } from "@/lib/format";

// A half-circle dial, 0 to 100%.
export function OddsDial({ p, label, size = 132 }: { p: number | null; label: string; size?: number }) {
  const r = size / 2 - 10;
  const cx = size / 2, cy = size / 2;
  const a = Math.PI * (1 - Math.min(100, Math.max(0, p ?? 0)) / 100);
  const x = cx + r * Math.cos(a), y = cy - r * Math.sin(a);
  return (
    <figure className="dial" style={{ width: size }}>
      <svg viewBox={`0 0 ${size} ${size / 2 + 14}`} role="img" aria-label={`${label}: ${p === null ? "no reading" : `${p.toFixed(0)}% chance`}`}>
        <path d={`M ${cx - r} ${cy} A ${r} ${r} 0 0 1 ${cx + r} ${cy}`} fill="none" stroke="var(--grid)" strokeWidth="12" />
        {p !== null && <path d={`M ${cx - r} ${cy} A ${r} ${r} 0 0 1 ${x.toFixed(1)} ${y.toFixed(1)}`} fill="none" stroke={oddsTone(p)} strokeWidth="12" />}
        <text x={cx} y={cy - 4} textAnchor="middle" fontSize="22" fontWeight="600" fill="var(--ink)">{p === null ? "–" : `${p.toFixed(0)}%`}</text>
        <text x={cx} y={cy + 12} textAnchor="middle" fontSize="11" fill="var(--muted)">{oddsWord(p)}</text>
      </svg>
      <figcaption className="small">{label}</figcaption>
    </figure>
  );
}

function driversText(o: Odds): string {
  return o.drivers.map((d) => `${d.about}: ${d.value} (${d.push > 0 ? "raises" : "lowers"} the odds)`).join("; ");
}

// The key countries' dials in a row; clicking one picks it for the chart below.
export function OddsRow({ data, pick, onPick }: { data: OddsReply; pick: string; onPick: (e: string) => void }) {
  return (
    <div className="dial-row">
      {data.countries.map((c) => (
        <button key={c.entity} className={`dial-btn${pick === c.entity ? " on" : ""}`} aria-pressed={pick === c.entity} onClick={() => onPick(c.entity)}>
          <OddsDial p={c.odds} label={c.name} />
          {c.in_recession && <span className="small warn-text">in recession now</span>}
        </button>
      ))}
    </div>
  );
}

export function OddsChart({ o, note }: { o: Odds; note: string }) {
  const option = useCallback(() => oddsOption(o), [o]);
  const ask = () => openAsk({ title: `${o.name}: odds of a recession within a year`, entity: o.entity, parts: [
    { key: "data", kind: "data", label: "Odds and drivers", text: `${o.odds}% (${dayText(o.month)}); model: ${MODEL_NAMES[o.model ?? ""] ?? ""}. Drivers: ${driversText(o)}. Recessions: ${o.recessions.map((r) => r.join(" to ")).join(", ")}.${o.yield_curve ? ` New York Fed yield-curve model: ${o.yield_curve.odds}% (gap ${o.yield_curve.spread} points, ${dayText(o.yield_curve.month)}).` : ""}` },
    { key: "how", kind: "description", label: "How it is worked out", text: note }] });
  if (o.odds === null) return <p className="muted">No reading for {o.name}: it needs quarterly GDP figures (and ideally the OECD leading indicator) from refresh.bat.</p>;
  const finding = `${o.name}: a ${o.odds.toFixed(0)}% chance a recession starts within a year (${oddsWord(o.odds)})`;
  return (
    <div className="card">
      <div className="card-head"><h3>{finding}</h3><CardAsk onAsk={ask} /></div>
      <EChart option={option} height={300} label={`Odds of a recession over time, ${o.name}`} />
      <div className="drivers small">
        <b>What moves the latest reading ({o.month}):</b>
        <ul>{o.drivers.map((d) => (
          <li key={d.feature}><span style={{ color: d.push > 0 ? "var(--bad)" : "var(--good)" }}>{d.push > 0 ? "▲" : "▼"}</span> {d.about}: <b>{d.value > 0 ? "+" : ""}{d.value}{d.unit === "%" ? "%" : ` ${d.unit}`}</b>
            {" "}({d.push > 0 ? "raises" : "lowers"} the odds{Math.abs(d.push) < 0.15 ? ", a little" : ""}) <ResearchNote at={`forecast.recession.${d.feature}`} /></li>))}</ul>
        {o.yield_curve && <p>New York Fed yield-curve model: <b>{o.yield_curve.odds.toFixed(0)}%</b>, with the 10-year yield {o.yield_curve.spread >= 0 ? "above" : "below"} the 3-month rate by {Math.abs(o.yield_curve.spread).toFixed(2)} points ({o.yield_curve.month}). <ResearchNote at="forecast.recession.yield_curve" /></p>}
      </div>
      <p className="caption">Grey bands are recessions (two quarters running of falling GDP). Model: {MODEL_NAMES[o.model ?? ""]}. {note}{" "}
        <ResearchNote at="forecast.recession.model" label="Research: can recessions be forecast?" /></p>
    </div>
  );
}

export function NowcastCard({ entity, name, compact = false }: { entity: string; name: string; compact?: boolean }) {
  const [n, setN] = useState<Nowcast | null>(null);
  useEffect(() => {
    let live = true;
    outlookApi.nowcast(entity).then((x) => live && setN(x)).catch(() => live && setN(null));
    return () => { live = false; };
  }, [entity]);
  const option = useCallback(() => trackOption(n ?? { entity, quarter: null, estimate: null }), [n, entity]);
  if (!n) return null;
  if (n.estimate === null) return compact ? null : <div className="card"><h3>{name}</h3><p className="muted small">{n.note}</p></div>;
  const ask = () => openAsk({ title: `${name}: growth this quarter (nowcast)`, entity, parts: [
    { key: "data", kind: "data", label: "Nowcast", text: `${n.quarter}: ${n.estimate}% on the quarter (range ${n.low} to ${n.high}); last official ${n.last_quarter}: ${n.last_actual}%. ${n.gdpnow ? `GDPNow ${n.gdpnow.quarter}: ${n.gdpnow.annualised}% a year.` : ""} Track: ${(n.track ?? []).map((t) => `${t.quarter} est ${t.estimate} actual ${t.actual}`).join("; ")}` },
    { key: "how", kind: "description", label: "How", text: n.note ?? "" }] });
  return (
    <div className="card">
      <div className="card-head"><h3>{name}: growth in {n.quarter} about {fmtPct(n.estimate)}</h3><CardAsk onAsk={ask} /></div>
      <p className="big-number">{fmtPct(n.estimate)} <span className="small muted">on the quarter ({fmtPct(n.annualised)} a year)</span></p>
      <p className="small">Likely range {fmtPct(n.low)} to {fmtPct(n.high)}. Last official figure, {n.last_quarter}: <b>{fmtPct(n.last_actual)}</b>.
        {n.gdpnow && <> Atlanta Fed GDPNow for {n.gdpnow.quarter}: <b>{fmtPct(n.gdpnow.annualised)} a year</b> ({fmtPct(n.gdpnow.quarterly, 2)} on the quarter).</>}</p>
      {!compact && (n.track?.length ?? 0) > 0 && <EChart option={option} height={220} label={`Nowcast track record, ${name}`} />}
      <p className="caption">{n.note}{n.typical_error ? ` Typically off by ${n.typical_error.toFixed(2)} points.` : ""} <ResearchNote at="forecast.nowcast.model" /></p>
    </div>
  );
}

function figNum(v: number, unit: string, decimals: number | null): string {
  const pct = unit.startsWith("%");
  return `${v.toFixed(Math.max(1, Math.min(2, decimals ?? 1)))}${pct ? "%" : ""}`;
}

/** Actual, the one before, the app's forecast and the surprise for a release with a figure. */
function ReleaseFigure({ r }: { r: Calendar["items"][number] }) {
  const f = r.figure;
  if (!f) return null;
  const n = (v: number) => figNum(v, f.unit, f.decimals);
  const s = f.surprise;
  return (
    <span className="small cal-fig">
      {" · "}{f.actual ? <>actual <b>{n(f.actual.value)}</b></> : <span className="muted">actual to come</span>}
      {f.before && <> · before {n(f.before.value)} <span className="muted">({f.before.period})</span></>}
      {f.forecast && !r.expected && <> · <span title={`The app's own forecast: ${f.forecast.how}`}>our forecast {n(f.forecast.value)}</span></>}
      {s !== undefined && s !== null && Math.abs(s) >= 0.05 && (
        <> · <span style={{ color: s > 0 ? "var(--pos, #174a9c)" : "var(--neg, #a8460a)" }} title="Actual less the app's forecast">
          {s > 0 ? "above" : "below"} by {Math.abs(s).toFixed(Math.max(1, Math.min(2, f.decimals ?? 1)))}</span></>)}
    </span>
  );
}

export function CalendarList({ data, showCountry = true }: { data: Calendar; showCountry?: boolean }) {
  const days = [...new Set(data.items.map((r) => r.nz_date))];
  const [alerts, setAlerts] = useState<Set<string>>(new Set());
  useEffect(() => {
    api.economyAlerts().then((a) => setAlerts(new Set(a.alerts.map((x) => `${x.entity}:${x.figure}`)))).catch(() => undefined);
  }, []);
  const bell = (entity: string, figure: string) => {
    const k = `${entity}:${figure}`;
    api.economyAlertSet(entity, figure, !alerts.has(k))
      .then((a) => setAlerts(new Set(a.alerts.map((x) => `${x.entity}:${x.figure}`)))).catch(() => undefined);
  };
  if (!data.items.length) return <p className="muted">No releases in this window.</p>;
  return (
    <div className="cal-list">
      {days.map((d) => (
        <section key={d} className={`cal-day${d === data.today ? " today" : ""}`}>
          <h3 className="cal-date">{new Date(`${d}T12:00:00`).toLocaleDateString("en-NZ", { weekday: "long", day: "numeric", month: "long" })}{d === data.today ? " (today)" : ""}</h3>
          <ul>
            {data.items.filter((r) => r.nz_date === d).map((r) => (
              <li key={`${r.country}-${r.title}-${r.date}`} className={r.past ? "muted" : ""}>
                <span className="cal-time">{r.nz_time.slice(-5)}</span>
                {showCountry && <Flag id={r.country} />}
                <span className="chip small">{r.kind_name}</span>
                <a href={r.url} target="_blank" rel="noreferrer">{r.title}</a>
                {r.period && <span className="small muted"> · {r.period}</span>}
                {r.estimated && <span className="small muted" title="Worked out from the publisher's usual timing: the week is right more often than the day"> · date estimated</span>}
                {r.expected && <span className="small"> · app nowcast <b>{fmtPct(r.expected.value)}</b></span>}
                <ReleaseFigure r={r} />
                {r.figure && (
                  <button className="link small" style={{ marginLeft: 6 }} aria-pressed={alerts.has(`${r.country}:${r.figure.id}`)}
                    title={alerts.has(`${r.country}:${r.figure.id}`) ? "Alert on: the Briefing tells you when a new figure is out. Click to stop."
                      : "Tell me on the Briefing when the next figure is out"}
                    onClick={() => bell(r.country, r.figure!.id)}>{alerts.has(`${r.country}:${r.figure.id}`) ? "🔔" : "🔕"}</button>)}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

export function AttentionCard({ entity, name }: { entity: string; name: string }) {
  const [a, setA] = useState<Attention | null>(null);
  useEffect(() => {
    let live = true;
    outlookApi.attention(entity).then((x) => live && setA(x)).catch(() => live && setA(null));
    return () => { live = false; };
  }, [entity]);
  const option = useCallback(() => viewsOption(a ?? { entity, points: [] }), [a, entity]);
  if (!a || (!a.points.length && !a.note)) return null;
  if (!a.points.length) return <div className="card"><h3>Wikipedia attention</h3><p className="muted small">{a.note}</p></div>;
  const ratio = a.ratio ?? 1;
  const finding = ratio >= 1.5 ? `${name}: read ${ratio.toFixed(1)} times as much as usual this week`
    : ratio <= 0.7 ? `${name}: read less than usual this week` : `${name}: read about as much as usual this week`;
  const ask = () => openAsk({ title: `${name}: Wikipedia attention`, entity, parts: [
    { key: "data", kind: "data", label: "Views a day", text: `${a.points.map(([d, v]) => `${d} ${v}`).join("; ")}. Usual ${a.usual}. Spikes: ${(a.spikes ?? []).map((s) => `${dayText(s.day)} ${s.times}x`).join(", ") || "none"}.` }] });
  return (
    <div className="card" id="attention">
      <div className="card-head"><h3>{finding}</h3><span><CardAsk onAsk={ask} /> <Link className="small" href="/outlook?tab=attention">Most read</Link></span></div>
      <EChart option={option} height={200} label={`Wikipedia views a day, ${name}`} />
      {(a.spikes?.length ?? 0) > 0 && <p className="small">Spikes: {a.spikes!.map((s) => `${s.day.slice(5)} (${s.times}× usual)`).join(", ")}. A spike usually means something is happening there; check the news for those days.</p>}
      <p className="caption">Daily readers of the English Wikipedia article &quot;{a.article}&quot; over 90 days (people, not bots), from Wikimedia. The dashed line is the usual level (the median of the four weeks before).{a.note ? ` ${a.note}` : ""}</p>
    </div>
  );
}

// Five weeks of views, the usual level dashed, the compared days shaded.
function JumpSpark({ j, by }: { j: Jump; by: "day" | "week" }) {
  const W = 132, H = 30, pad = 2;
  const ys = j.points.map((p) => p[1]);
  const n = ys.length;
  if (n < 2) return null;
  const lo = Math.min(...ys, j.usual), hi = Math.max(...ys, j.usual);
  const x = (i: number) => pad + (i / (n - 1)) * (W - 2 * pad);
  const y = (v: number) => H - pad - ((v - lo) / (hi - lo || 1)) * (H - 2 * pad);
  const path = ys.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("");
  const from = x(Math.max(0, n - (by === "day" ? 1 : 7) - 0.5));
  return (
    <svg width={W} height={H} aria-hidden className="jump-spark">
      <rect x={from} y={0} width={W - from} height={H} style={{ fill: "var(--grid)" }} />
      <line x1={pad} x2={W - pad} y1={y(j.usual)} y2={y(j.usual)} stroke="var(--muted)" strokeDasharray="3 2" strokeWidth={1} />
      <path d={path} fill="none" stroke="var(--series-1)" strokeWidth={1.4} />
    </svg>
  );
}

const FLOORS = [500, 2000, 10000];

// Countries whose article views moved most against their usual level, not just the most read.
export function JumpsCard({ onPick }: { onPick?: (entity: string, name: string) => void }) {
  const [by, setBy] = useState<"day" | "week">("day");
  const [falls, setFalls] = useState(false);
  const [floor, setFloor] = useState(2000);
  const [d, setD] = useState<Jumps | null>(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    outlookApi.attentionJumps(by, floor, falls).then((x) => live && setD(x)).catch(() => live && setD(null));
    return () => { live = false; };
  }, [by, floor, falls, tick]);
  const running = d?.sweep?.running ?? false;
  useEffect(() => {
    if (!running) return;
    const t = setTimeout(() => setTick((n) => n + 1), 15000);
    return () => clearTimeout(t);
  }, [running, tick]);
  if (!d) return <div className="card"><h3>Biggest jumps in readers</h3><p className="muted small">Loading…</p></div>;
  const what = by === "day" ? (d.day ? `on ${dayText(d.day)}` : "on the latest day") : "over the last seven days";
  const title = falls ? `Countries read less than usual ${what}` : `Countries read most above their usual level ${what}`;
  const ask = () => openAsk({ title: falls ? "Countries people stopped reading about" : "Countries with a sudden jump in readers", parts: [
    { key: "data", kind: "data", label: "Jumps", text: d.countries.map((c) => `${c.name}: ${c.ratio}x usual (${(by === "day" ? c.latest : c.week_avg).toLocaleString()} views a day against ${c.usual.toLocaleString()} usual)`).join("\n") }] });
  return (
    <div className="card">
      <div className="card-head"><h3>{title}</h3><CardAsk onAsk={ask} /></div>
      <div className="jump-controls small">
        <span className="seg" role="group" aria-label="Compare">
          <button className={by === "day" ? "on" : ""} aria-pressed={by === "day"} onClick={() => setBy("day")}>Latest day</button>
          <button className={by === "week" ? "on" : ""} aria-pressed={by === "week"} onClick={() => setBy("week")}>Last 7 days</button>
        </span>
        <span className="seg" role="group" aria-label="Direction">
          <button className={!falls ? "on" : ""} aria-pressed={!falls} onClick={() => setFalls(false)}>Rises</button>
          <button className={falls ? "on" : ""} aria-pressed={falls} onClick={() => setFalls(true)}>Falls</button>
        </span>
        <label>At least <select value={floor} onChange={(e) => setFloor(Number(e.target.value))}>
          {FLOORS.map((f) => <option key={f} value={f}>{f.toLocaleString()}</option>)}</select> {falls ? "usual" : ""} views a day</label>
      </div>
      {d.note && <p className="muted small">{d.note}</p>}
      {running && <p className="muted small">Checking every country article: {d.sweep?.done ?? 0} of {d.sweep?.total ?? "?"} so far. The list fills in as they arrive.</p>}
      {!running && d.sweep?.note && <p className="muted small">{d.sweep.note}</p>}
      {d.countries.length === 0 && !running && !d.note && <p className="muted small">No country is {falls ? "below" : "above"} its usual level with that many readers.</p>}
      {d.countries.length > 0 && (
        <table className="jump-table small">
          <thead><tr><th></th><th>Country</th><th className="num">Against usual</th><th className="num">{by === "day" ? "Views that day" : "Views a day"}</th><th className="num">Usual</th><th>Last five weeks</th></tr></thead>
          <tbody>{d.countries.map((c, i) => (
            <tr key={c.entity}>
              <td className="muted">{i + 1}.</td>
              <td>{onPick ? <button className="linkish" onClick={() => onPick(c.entity, c.name)} title="Show its 90 days below"><Flag id={c.entity} />{c.name}</button>
                : <Link href={`/entity/${c.entity}#attention`}><Flag id={c.entity} />{c.name}</Link>}</td>
              <td className="num"><b>{c.ratio.toFixed(1)}×</b></td>
              <td className="num">{(by === "day" ? c.latest : c.week_avg).toLocaleString()}</td>
              <td className="num muted">{c.usual.toLocaleString()}</td>
              <td><JumpSpark j={c} by={by} /></td>
            </tr>))}</tbody>
        </table>
      )}
      <p className="caption">Daily readers of each country&apos;s English Wikipedia article (people, not bots), from Wikimedia: {by === "day" ? "the latest day" : "the last seven days' average"} against the usual level, the median of the four weeks before. Countries below the floor are left out so a jump from a few hundred readers does not top the list.
        {d.total ? ` ${d.have} of ${d.total} countries have figures.` : ""} The shaded part of each line is what is compared; the dashed line is the usual level.</p>
    </div>
  );
}

// The country page's Outlook card: the odds and the nowcast in two lines.
export function OutlookCard({ entity, name }: { entity: string; name: string }) {
  const [o, setO] = useState<Odds | null>(null);
  const [n, setN] = useState<Nowcast | null>(null);
  useEffect(() => {
    let live = true;
    outlookApi.odds([entity]).then((x) => live && setO(x.countries[0] ?? null)).catch(() => {});
    outlookApi.nowcast(entity).then((x) => live && setN(x)).catch(() => {});
    return () => { live = false; };
  }, [entity]);
  if ((!o || o.odds === null) && (!n || n.estimate === null)) return null;
  const ask = () => openAsk({ title: `${name}: the economic outlook`, entity, parts: [
    { key: "data", kind: "data", label: "Odds and nowcast", text: `${o?.odds !== null && o ? `Recession odds ${o.odds}% (${dayText(o.month)}); ${driversText(o)}.` : ""} ${n?.estimate !== null && n ? `Nowcast ${n.quarter}: ${n.estimate}% (range ${n.low} to ${n.high}).` : ""}` }] });
  return (
    <div className="card" id="outlook">
      <div className="card-head"><h3>Outlook</h3><span><CardAsk onAsk={ask} /> <Link className="small" href={`/outlook?tab=recession&country=${entity}`}>More</Link></span></div>
      <div className="outlook-mini">
        {o && o.odds !== null && <OddsDial p={o.odds} label="recession within a year" size={116} />}
        <div className="small">
          {o && o.odds !== null && <p>Chance a recession starts within a year: <b style={{ color: oddsTone(o.odds) }}>{o.odds.toFixed(0)}%</b> ({oddsWord(o.odds)}){o.in_recession ? "; in one now" : ""}.
            {o.drivers[0] && <> Biggest push: {o.drivers[0].about} ({o.drivers[0].push > 0 ? "up" : "down"}).</>}</p>}
          {n && n.estimate !== null && <p>Growth this quarter ({n.quarter}): about <b>{fmtPct(n.estimate)}</b>, likely {fmtPct(n.low)} to {fmtPct(n.high)}.
            {n.gdpnow && <> GDPNow: {fmtPct(n.gdpnow.annualised)} a year.</>}</p>}
        </div>
      </div>
      <p className="caption">Simple, explained models from the OECD leading indicator, central bank rates and GDP; not forecasts to bet on.</p>
    </div>
  );
}

// The Briefing's two lines: what comes out this week, and which countries people read about yesterday.
export function BriefComingUp() {
  const [d, setD] = useState<Calendar | null>(null);
  useEffect(() => { outlookApi.calendar(undefined, 7).then(setD).catch(() => setD(null)); }, []);
  const next = d?.items.filter((r) => !r.past) ?? [];
  if (!next.length) return null;
  return (
    <div className="brief-keys">
      <h3 className="brief-group-head">Coming up this week</h3>
      <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>
        {next.slice(0, 10).map((r) => <li key={`${r.country}-${r.title}-${r.date}`}><Flag id={r.country} />{r.nz_time}: {r.title}{r.expected ? ` (nowcast ${fmtPct(r.expected.value)})` : ""}</li>)}
      </ul>
      <Link href="/outlook?tab=calendar" className="small">Release calendar</Link>
    </div>
  );
}

export function BriefMostRead() {
  const [d, setD] = useState<import("@/lib/outlook").AttentionTop | null>(null);
  useEffect(() => { outlookApi.attentionTop().then(setD).catch(() => setD(null)); }, []);
  const jumps = d?.key?.filter((k) => (k.ratio ?? 0) >= 1.5) ?? [];
  if (!d || (!d.countries?.length && !jumps.length)) return null;
  return (
    <div className="brief-keys">
      <h3 className="brief-group-head">Most read on Wikipedia{d.day ? `, ${dayText(d.day)}` : ""}</h3>
      <div className="chips-row small">
        {d.countries.slice(0, 8).map((c) => <Link key={c.entity} href={`/entity/${c.entity}#attention`} className="chip"><Flag id={c.entity} />{c.name} #{c.rank}</Link>)}
      </div>
      {jumps.length > 0 && <p className="small">Read more than usual this week: {jumps.map((k) => `${k.name} (${k.ratio!.toFixed(1)}×)`).join(", ")}.</p>}
      <p className="caption">Country articles among the day&apos;s 1,000 most read. <Link href="/outlook?tab=attention">More</Link></p>
    </div>
  );
}
