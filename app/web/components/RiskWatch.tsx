"use client";

import Link from "next/link";
import { Fragment, useEffect, useState } from "react";
import CardAsk from "@/components/CardAsk";
import Fold from "@/components/Fold";
import { openAsk } from "@/lib/ai";
import { api, type RiskWatch, type WatchRow } from "@/lib/api";
import { useEntityNames } from "@/lib/flags";
import { dayText } from "@/lib/format";
import { pred } from "@/lib/predictions";

// Transport > Sea (Sea lane watch) and Port pressure (Port watch): where each lane or port stands,
// a rough chance of a disrupted week (ships 25% under normal) in the next 30 days, and what one
// would cost. The working is in the API (risk_watch.py); a row opens to show each part.

type Kind = "port" | "chokepoint";
type View = "top" | "main" | "risky" | "mine" | "below" | "all";

const LEVEL_TONE = { low: "tone-good", medium: "", high: "tone-bad" } as const;
const STATUS = { normal: ["Normal", "tone-good"], below: ["Below normal", ""], disrupted: ["Disrupted", "tone-bad"] } as const;
const VIEWS: Record<Kind, [View, string][]> = {
  chokepoint: [["main", "Main 6"], ["risky", "Medium or high chance"], ["mine", "On my countries' routes"], ["all", "All"]],
  port: [["top", "Top risks"], ["mine", "My countries"], ["below", "Below normal now"], ["all", "All ports"]],
};
const SIZES = [[100, "Top 100 by ship calls"], [300, "Top 300"], [0, "Any size"]] as const;
const ask = (title: string, label: string, text: string) => openAsk({ title, parts: [{ key: title, kind: "data", label, text }] });
const pct = (p: number) => `${Math.round(p * 100)}%`;
const signed = (v: number | null) => (v == null ? "" : `${v > 0 ? "+" : ""}${Math.round(v)}%`);

function NowBar({ r }: { r: WatchRow }) {
  const ref = r.basis === "usual" && r.status !== "normal" ? r.usual_weekly : r.normal_weekly;
  const ratio = ref && r.now_weekly != null ? r.now_weekly / ref : null;
  if (ratio == null) return null;
  const w = Math.max(2, Math.min(100, Math.round((ratio / 1.4) * 100)));
  const down = r.status && r.status !== "normal";
  return (
    <span aria-hidden style={{ display: "block", position: "relative", width: 110, height: 6, borderRadius: 3, background: "var(--surface-2)", marginTop: 4 }}>
      <span style={{ position: "absolute", left: 0, top: 0, bottom: 0, width: `${w}%`, borderRadius: 3, background: down ? "var(--series-8)" : "var(--accent)" }} />
      <span style={{ position: "absolute", top: -3, bottom: -3, width: 2, left: `${100 / 1.4}%`, background: "var(--ink-2)" }} />
    </span>
  );
}

function Row({ r, open, onOpen, logged, onLog }: { r: WatchRow; open: boolean; onOpen: () => void; logged?: string; onLog: () => void }) {
  const name = useEntityNames();
  const [label, tone] = r.status ? STATUS[r.status] : ["Too few ships to call", "muted"];
  const unit = r.kind === "port" ? "calls" : "ships";
  const usual = r.basis === "usual" && r.vs_usual != null && r.status !== "normal";
  const ref = usual ? r.usual_weekly : r.normal_weekly;
  const since = usual ? `${signed(r.vs_usual)} on usual years` : signed(r.vs_normal);
  const pressure = r.kind === "port" ? `/transport?tab=pressure&place=port:${encodeURIComponent(r.id)}` : `/transport?tab=pressure&place=chokepoint:${encodeURIComponent(r.id)}`;
  return (
    <Fragment>
      <tr style={{ cursor: "pointer" }} onClick={onOpen} className={open ? "on" : ""}>
        <td><b>{r.name}</b>{r.entity_id && r.kind === "port" ? <span className="muted"> {name(r.entity_id)}</span> : null}
          {r.kind === "chokepoint" && r.shores?.length ? <div className="muted">{r.shores.join(", ")}</div> : null}</td>
        <td className="nowrap">{r.now_weekly == null ? "" : Math.round(r.now_weekly).toLocaleString()}
          {ref ? <span className="muted"> vs {Math.round(ref).toLocaleString()} ({since})</span> : null}<NowBar r={r} /></td>
        <td><b className={tone}>{label}</b></td>
        <td className="hide-narrow"><div className="chips-row" style={{ margin: 0 }}>{r.tags.slice(0, 3).map((t) => <span key={t} className="chip">{t}</span>)}</div></td>
        <td>{r.chance == null ? <span className="muted">{r.note}</span>
          : <><span className={`pill ${r.level ? LEVEL_TONE[r.level] : ""}`}>{r.level} · {pct(r.chance)}</span>
            {r.status === "disrupted" ? <div className="muted">still disrupted</div> : null}</>}</td>
        <td>{r.impact ? <><b>{r.impact.level ?? ""}</b><div className="muted">{r.impact.text}</div></> : <span className="muted">not known</span>}</td>
        <td className="nowrap">{r.chance != null ? <button className="link" disabled={!!logged} onClick={(e) => { e.stopPropagation(); onLog(); }}>{logged ?? "Log this call"}</button> : null}</td>
      </tr>
      {open ? (
        <tr><td colSpan={7} style={{ background: "var(--surface-2)" }}>
          <div className="small" style={{ display: "grid", gap: 16, gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", padding: "4px 2px" }}>
            <div>
              <b>{r.chance == null ? "No chance worked out" : `How we got ${pct(r.chance)}`}</b>
              <div className="muted" style={{ margin: "2px 0 4px" }}>Each line is its own chance; together 1 − (1 − a)(1 − b)…, at most 95%.</div>
              <table className="small" style={{ width: "100%" }}><tbody>
                {r.parts.map((p, i) => <tr key={i}><td>{p.label}</td><td className="num nowrap">{pct(p.p)}</td></tr>)}
                {r.chance != null ? <tr><td><b>Together</b></td><td className="num"><b>{pct(r.chance)}</b></td></tr> : null}
              </tbody></table>
              {r.crowd?.length ? <div style={{ marginTop: 6 }}>Crowd, shown beside not mixed in: {r.crowd.map((c) => (
                <div key={c.key}>{c.url ? <a href={c.url} target="_blank" rel="noreferrer">{c.title}</a> : c.title} <b>{pct(c.chance)}</b>
                  <span className="muted"> ({c.site}{c.closes ? `, closes ${dayText(c.closes)}` : ""})</span></div>))}</div> : null}
            </div>
            <div>
              <b>If it happens</b>
              {r.impact ? <ul style={{ margin: "4px 0", paddingLeft: 18 }}>
                <li>{r.impact.text}{r.impact.share != null ? `, about ${Math.round(r.impact.share)}% of a normal month` : ""} <span className="muted">({r.impact.basis})</span></li>
                {r.impact.lines.map((l) => <li key={l}>{l}</li>)}</ul> : <p className="muted">No past hits here or at places like it yet.</p>}
              <div className="muted">Usually about {Math.round(r.weekly ?? 0).toLocaleString()} {unit} a week.
                {r.usual_weekly != null && r.vs_usual != null ? ` In the busiest three of the last six years, ${Math.round(r.usual_weekly).toLocaleString()} (${signed(r.vs_usual)}).` : ""} Four weeks to {dayText(r.as_of)}.</div>
            </div>
            <div>
              <b>Open</b>
              <ul style={{ margin: "4px 0", paddingLeft: 18 }}>
                <li><Link href={pressure}>Weekly chart on Port pressure</Link></li>
                {r.kind === "port" ? <li><Link href={`/transport?tab=goods`}>Goods by port</Link></li>
                  : <li><Link href={`/transport?tab=whatif&kind=chokepoint&id=${encodeURIComponent(r.name)}`}>What if it&apos;s cut</Link></li>}
                {r.lat != null && r.lon != null ? <li><Link href={`/?at=${r.lon},${r.lat},${r.kind === "port" ? 10 : 6}&show=${r.kind === "port" ? "ports" : "chokepoints"}`}>On the map</Link></li> : null}
              </ul>
            </div>
          </div>
        </td></tr>) : null}
    </Fragment>
  );
}

export function RiskWatchCard({ kind }: { kind: Kind }) {
  const [view, setView] = useState<View>(kind === "port" ? "top" : "main");
  const [region, setRegion] = useState("");
  const [size, setSize] = useState(300);
  const [grouped, setGrouped] = useState(kind === "port");
  const [limit, setLimit] = useState(10);
  const [d, setD] = useState<RiskWatch | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [logged, setLogged] = useState<Record<string, string>>({});
  useEffect(() => {
    setErr(null);
    api.riskWatch({ kind, view, region: region || undefined, size: kind === "port" && size ? size : undefined, limit })
      .then(setD).catch((e) => setErr(String(e).slice(0, 200)));
  }, [kind, view, region, size, limit]);
  useEffect(() => { setLimit(kind === "port" ? 10 : 6); }, [kind, view, region, size]);

  const log = (r: WatchRow) => {
    if (r.chance == null) return;
    const due = new Date(Date.now() + 30 * 864e5).toISOString().slice(0, 10);
    const still = r.status === "disrupted";
    const what = r.kind === "port" ? `ship calls at ${r.name}` : `ships through ${r.name}`;
    pred.add({ question: still ? `Will ${what} still be 25% or more below normal in the four weeks to ${due}?`
      : `Will ${what} have a week 25% or more below normal by ${due}?`, kind: "binary", who_kind: "app",
      who: r.kind === "port" ? "Worldmodel (port watch)" : "Worldmodel (sea lane watch)", chance: r.chance, due, category: "economy",
      entity: r.entity_id ?? undefined, disrupt_key: `${r.kind}:${r.id}:${still ? "still" : "hit"}`, why: r.parts.map((p) => `${p.label} (${pct(p.p)})`).join("; ") })
      .then(() => setLogged((x) => ({ ...x, [r.id]: "Logged" }))).catch((e) => setLogged((x) => ({ ...x, [r.id]: String(e).slice(0, 80) })));
  };

  const title = kind === "port" ? "Port watch: the ports most at risk in the next 30 days" : "Sea lane watch: how they stand and the chance of trouble in the next 30 days";
  const t = d?.tiles;
  const order = (id: string | null) => { const i = (d?.regions ?? []).findIndex((x) => x.id === id); return i < 0 ? 99 : i; };
  const regionName = (id: string | null) => d?.regions.find((x) => x.id === id)?.name ?? "Elsewhere";
  const rows = d?.rows ?? [];
  const groups: [string | null, WatchRow[]][] = grouped && kind === "port" && !region
    ? [...rows.reduce((m, r) => m.set(r.region, [...(m.get(r.region) ?? []), r]), new Map<string | null, WatchRow[]>())]
      .sort(([a], [b]) => order(a) - order(b))
    : [[null, rows]];
  return (
    <div className="card" style={{ marginBottom: 16 }}>
      <div className="card-head"><h3>{title}</h3>
        <CardAsk onAsk={() => ask(title, "Place, status, against normal, chance in 30 days, impact, reasons",
          rows.map((r) => `${r.name}\t${r.status ?? ""}\t${signed(r.basis === "usual" ? r.vs_usual : r.vs_normal)}\t${r.chance == null ? "" : pct(r.chance)}\t${r.impact?.level ?? ""} ${r.impact?.text ?? ""}\t${r.parts.map((p) => p.label).join("; ")}`).join("\n"))} /></div>
      {t ? (
        <div className="tiles" style={{ margin: "8px 0 12px" }}>
          {kind === "port" ? <>
            <div className="tile card" title="Smaller ports are too noisy to call: one ship more or less is a big change there"><div className="value">{t.below + t.disrupted}</div>
              <div className="label">10% or more below normal, of the {t.judged.toLocaleString()} ports with 20 or more calls a week</div></div>
            <div className="tile card"><div className="value">{t.high}</div><div className="label">with a high chance</div></div>
            <div className="tile card"><div className="value">{t.medium}</div><div className="label">with a medium chance</div></div>
            <div className="tile card"><div className="value">{t.storms}</div><div className="label">with rough weather or a storm alert ahead</div></div>
          </> : <>
            <div className="tile card"><div className="value">{t.disrupted}</div><div className="label">disrupted (25%+ below)</div></div>
            <div className="tile card"><div className="value">{t.below}</div><div className="label">below normal</div></div>
            <div className="tile card"><div className="value">{t.normal}</div><div className="label">normal</div></div>
            <div className="tile card"><div className="value">{t.high + t.medium}</div><div className="label">with a medium or high chance</div></div>
          </>}
        </div>) : null}
      <div className="chips-row small">
        <span className="seg" role="group" aria-label="Show">{VIEWS[kind].map(([v, l]) => (
          <button key={v} className={view === v ? "on" : ""} onClick={() => setView(v)}>{v === "all" && t ? `${l} (${t.total.toLocaleString()})` : l}</button>))}</span>
        {kind === "port" ? <>
          <label>Region <select value={region} onChange={(e) => setRegion(e.target.value)}><option value="">Whole world</option>
            {(d?.regions ?? []).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
          <label>Size <select value={size} onChange={(e) => setSize(Number(e.target.value))}>{SIZES.map(([n, l]) => <option key={n} value={n}>{l}</option>)}</select></label>
          <label><input type="checkbox" checked={grouped} onChange={(e) => setGrouped(e.target.checked)} /> Group by region</label>
        </> : null}
      </div>
      {err ? <p className="small tone-bad">Could not load: {err}</p> : !d ? <p className="small muted">Working it out (the first time reads the weather forecast for ports, which takes a few seconds)…</p> : (
        <div style={{ overflowX: "auto" }}>
          <table className="small">
            <thead><tr><th>{kind === "port" ? "Port" : "Sea lane"}</th><th>{kind === "port" ? "Calls a week vs normal" : "Ships a week vs normal"}</th><th>Where it stands</th>
              <th className="hide-narrow">What&apos;s driving it</th><th>Chance in 30 days</th><th>If it happens</th><th /></tr></thead>
            <tbody>{groups.map(([g, list]) => (
              <Fragment key={g ?? "all"}>
                {grouped && kind === "port" && !region ? <tr><td colSpan={7} className="ink-2" style={{ paddingTop: 12 }}><b>{regionName(g)}</b></td></tr> : null}
                {list.map((r) => <Row key={r.id} r={r} open={open === r.id} onOpen={() => setOpen(open === r.id ? null : r.id)} logged={logged[r.id]} onLog={() => log(r)} />)}
              </Fragment>))}
              {!rows.length ? <tr><td colSpan={7} className="muted">Nothing here{view === "mine" ? " for your key countries" : ""}.</td></tr> : null}</tbody>
          </table>
        </div>)}
      {d ? (
        <div className="chips-row small" style={{ marginTop: 8 }}>
          {d.count > rows.length ? <>
            <button onClick={() => setLimit(limit + 20)}>Show the next {Math.min(20, d.count - rows.length)}</button>
            <button onClick={() => setLimit(d.count)}>Show all {d.count.toLocaleString()}</button></> : null}
          <span className="muted">{rows.length} of {d.count.toLocaleString()} shown. Click a row for how the chance was worked out.</span>
        </div>) : null}
      {d?.notes.map((n) => <p key={n} className="caption">{n}</p>)}
      <Fold head={<span className="small">How the chance and the cost are worked out</span>}><p className="caption">
        Where it stands is the last four full weeks against normal (the same weeks of earlier years, scaled by the eight weeks before). Disrupted is 25% or more below,
        below normal 10%. So that a long shutdown does not come to look normal, {kind === "port" ? "a port at half or less" : "a lane 25% or more below"} the same weeks in the busiest three
        of the six years before is disrupted too.
        The chance is a rule of thumb for a week 25% or more below normal in the next 30 days (for a place already disrupted, that it is still disrupted in four weeks),
        joined from its parts: how often it happened in these months since 2019, gales, big waves or heavy rain in the 7-day forecast
        {d ? ` (${d.forecast_ports} ports with weather history)` : ""} weighed by how much they mattered before, GDACS storm alerts nearby, Strike watch,
        fighting nearby and CrisisWatch, and how past dips like this one went on. Low is under 20%, medium under 40%. The impact is this place&apos;s own past hits, or
        the middle hit for its kind of place scaled to its size: small under 5% of a normal month lost, moderate under 15%, large under 35%.
        Log this call puts it in your log (Forecasts); it settles from the weekly figures.{d?.as_of ? ` Weeks to ${dayText(d.as_of)}.` : ""}
      </p></Fold>
    </div>
  );
}
