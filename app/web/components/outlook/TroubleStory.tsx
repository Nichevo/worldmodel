"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import CardAsk from "@/components/CardAsk";
import { openAsk } from "@/lib/ai";
import ResearchNote from "@/components/ResearchNote";
import { get } from "@/lib/api";
import { dayText } from "@/lib/format";

// Trouble, then and now: for one country, each kind of trouble's own past (how often, last time, worst, a strip),
// the forecast's line over time (a dotted back-cast from today's model, then the real calls) and each change with
// what moved it (inputs split exactly, the refitted model) and what else happened between the two calls.
// Used under a row of Forecasts > Trouble ahead and as a card on the country page.

export type Strip = { from: string; step: "year" | "month"; v: (number | null)[] };
export type Past = { head: string; sub: string; strip?: Strip; list?: (string | number)[][] } & Record<string, unknown>;
type Part = { k?: string; label: string; from: string; to: string; share: number; input: boolean };
type Around = { day: string; text: string; url: string | null; input: boolean; kind: string; source?: string };
type Change = { from: number; to: number; change: number; made_from: string; made_to: string; origin_from: string; origin_to: string;
  why_to: string[]; parts: Part[]; exact: boolean; reason: string; around: Around[] };
type Kind = { label: string; past: Past | null; calls: [string, string, number][]; backcast: [string, number][]; changes: Change[];
  latest: { value: number; lo: number | null; hi: number | null; origin: string; made: string; why: string[] } | null };
export type Story = { entity: string; name: string; kinds: Record<string, Kind>; backcast_on: boolean };

export const KINDS = ["downturn", "recession", "currency_crash", "crisis", "coup", "protest_wave", "fighting", "fighting_start", "quake"] as const;
const NONE: Record<string, string> = {
  downturn: "No yearly growth figures, so no model here.",
  recession: "No quarterly GDP, so no recession model. Economy shrinks is the yearly stand-in.",
  crisis: "Not on Crisis Group's CrisisWatch list.",
  coup: "No income figures, so no coup model.",
  fighting: "No deaths in fighting in the last year.",
  quake: "No magnitude 6+ quake in or near it since 1976, so no call is made.",
  currency_crash: "No call: no monthly exchange rates, under 2%, or the model is not beating the base rate yet.",
  protest_wave: "No call: no ACLED protest record, under 2%, or the model is not beating the base rate yet.",
  fighting_start: "No call: it has had fighting in the last year (see deaths next month), or the chance is under 2%.",
};

export const fmt = (v: number | null | undefined, fam: string) =>
  v == null ? "–" : fam === "fighting" ? Math.round(v).toLocaleString() : `${Math.round(100 * v)}%`;
export const fmtChange = (d: number, fam: string) =>
  fam === "fighting" ? `${d > 0 ? "+" : ""}${Math.round(d).toLocaleString()}` : `${d > 0 ? "+" : ""}${Math.round(100 * d)} pts`;
const share = (d: number, fam: string) =>
  fam === "fighting" ? `${d > 0 ? "+" : ""}${Math.round(d).toLocaleString()}` : `${d > 0 ? "+" : ""}${(100 * d).toFixed(Math.abs(100 * d) < 1 ? 1 : 0)}`;

export function StripBar({ s: whole, height = 10, tail }: { s: Strip; height?: number; tail?: number }) {
  // tail: only the last so many cells, labelled from where they start
  const cut = tail && whole.v.length > tail ? whole.v.length - tail : 0;
  const s = { ...whole, v: whole.v.slice(cut) };
  const [y0, m0] = whole.from.split("-").map(Number);
  const first = whole.step === "year" ? String(y0 + cut) : String(Math.floor((y0 * 12 + (m0 || 1) - 1 + cut) / 12));
  const last = s.step === "year" ? String(Number(first) + s.v.length - 1) : "now";
  return (
    <div>
      <div style={{ display: "flex", gap: 1, height, margin: "3px 0 1px" }} aria-hidden>
        {s.v.map((v, i) => (
          <i key={i} style={{ flex: 1, minWidth: 0, background: v == null ? "transparent" : v > 0 ? "var(--bad, #c8371e)" : "var(--surface-2, #eee)",
            opacity: v == null ? 1 : v > 0 ? 0.35 + 0.65 * Math.min(1, v) : 1 }} />))}
      </div>
      <div className="small muted" style={{ display: "flex", justifyContent: "space-between" }}><span>{first}</span><span>{last}</span></div>
    </div>
  );
}

function Line({ k, fam }: { k: Kind; fam: string }) {
  const back = k.backcast.map(([d, v]) => [d, v] as [string, number]);
  const real = k.calls.map(([made, , v]) => [made.slice(0, 7), v] as [string, number]);
  const pts = [...back, ...real];
  if (pts.length < 2 && real.length < 1) return null;
  const t = (d: string) => { const [y, m] = d.split("-").map(Number); return y * 12 + (m || 1) - 1; };
  const xs = pts.map(([d]) => t(d));
  const lo = Math.min(...xs), hi = Math.max(...xs, lo + 1);
  const top = Math.max(...pts.map(([, v]) => v), fam === "fighting" ? 10 : 0.05);
  const W = 300, H = 90;
  const x = (d: string) => 4 + ((t(d) - lo) / (hi - lo)) * (W - 8);
  const y = (v: number) => H - 4 - (v / top) * (H - 14);
  const path = (a: [string, number][]) => a.map(([d, v], i) => `${i ? "L" : "M"}${x(d).toFixed(1)},${y(v).toFixed(1)}`).join("");
  const joined = back.length && real.length ? [back[back.length - 1], ...real] : real;
  return (
    <div>
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" style={{ width: "100%", height: 90, display: "block" }} role="img"
        aria-label={`${k.label} over time`}>
        <line x1={0} x2={W} y1={H - 4} y2={H - 4} stroke="var(--line, #ddd)" />
        <text x={2} y={10} fontSize={9} fill="var(--ink-3, #888)">{fmt(top, fam)}</text>
        {back.length > 1 && <path d={path(back)} fill="none" stroke="var(--ink-3, #999)" strokeWidth={1.5} strokeDasharray="3 3" vectorEffect="non-scaling-stroke" />}
        {joined.length > 1 && <path d={path(joined)} fill="none" stroke="var(--bad, #c8371e)" strokeWidth={2} vectorEffect="non-scaling-stroke" />}
        {real.map(([d, v], i) => <circle key={i} cx={x(d)} cy={y(v)} r={2.5} fill="var(--bad, #c8371e)" />)}
      </svg>
      <div className="small muted" style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
        <span>{back.length ? `back-cast from ${back[0][0].slice(0, 4)} (today's model, not a past call)` : pts[0]?.[0]}</span>
        <span>{real.length ? `real calls from ${real[0][0]}` : "no real calls yet"}</span>
      </div>
    </div>
  );
}

export function WhyMoved({ c, fam, name, label }: { c: Change; fam: string; name: string; label: string }) {
  const most = Math.max(...c.parts.map((p) => Math.abs(p.share)), 1e-9);
  const ask = () => openAsk({ title: `Why ${label.toLowerCase()} moved for ${name}`, parts: [
    { key: "move", kind: "data", label: "The two calls", text: `${label}, ${name}: ${fmt(c.from, fam)} (made ${c.made_from}, for ${c.origin_from}) → ${fmt(c.to, fam)} (made ${c.made_to}, for ${c.origin_to})` },
    { key: "parts", kind: "data", label: "What moved it", text: c.parts.map((p) => `${p.label}${p.from || p.to ? `: ${p.from} → ${p.to}` : ""}: ${share(p.share, fam)}`).join("\n") || "No inputs kept; reasons now: " + c.why_to.join("; ") },
    { key: "around", kind: "data", label: "What happened between the calls", text: c.around.map((a) => `${dayText(a.day)} ${a.input ? "[input] " : ""}${a.text}`).join("\n") || "Nothing kept" }] });
  return (
    <div className="small" style={{ display: "grid", gap: 12, gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", padding: "6px 0" }}>
      <div>
        <b>What moved it</b>
        {c.parts.length ? (
          <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) 90px 56px", gap: "4px 8px", alignItems: "center", marginTop: 4 }}>
            {c.parts.map((p, i) => {
              const w = (Math.abs(p.share) / most) * 50;
              const up = p.share > 0;
              return [
                <span key={`l${i}`}>{p.label}{p.from || p.to ? <span className="muted"> {p.from} → {p.to}</span> : null}
                  {p.k ? <> <ResearchNote at={`forecast.${fam}.${p.k}`} /></> : null}</span>,
                <span key={`b${i}`} style={{ position: "relative", height: 10, background: "var(--surface-2, #eee)", borderRadius: 2 }}>
                  <i style={{ position: "absolute", top: 0, bottom: 0, left: `${up ? 50 : 50 - w}%`, width: `${w}%`, background: up ? "var(--bad, #c8371e)" : "var(--good, #2e7d32)", borderRadius: 2 }} />
                  <i style={{ position: "absolute", top: -2, bottom: -2, left: "50%", width: 1, background: "var(--ink-3, #999)" }} />
                </span>,
                <span key={`v${i}`} className="mono" style={{ textAlign: "right" }}>{share(p.share, fam)}</span>];
            })}
            <b>Together</b><span /><b className="mono" style={{ textAlign: "right" }}>{share(c.change, fam)}</b>
          </div>) : (
          <p className="muted" style={{ margin: "4px 0" }}>The earlier call was kept before the app saved its inputs as numbers, so only its reasons now: {c.why_to.join("; ")}</p>)}
        {c.parts.length ? <p className="muted" style={{ margin: "6px 0 0" }}>{fam === "fighting"
          ? "Next month's deaths lean on the last two months and the usual level, on a log scale; each part is its weight times its change."
          : "Each input's weight times its change, which together make the whole move in log-odds, shown in percentage points."}{!c.exact ? " The two calls were the same before rounding, so the split is rough." : ""}</p> : null}
      </div>
      <div>
        <b>What happened between the calls</b>
        {c.around.length ? (
          <ul style={{ margin: "4px 0", paddingLeft: 16 }}>
            {c.around.map((a, i) => (
              <li key={i} style={{ margin: "3px 0" }}>
                <span className={`pill${a.input ? " tone-bad" : ""}`} style={{ marginRight: 6 }}>{a.input ? "input" : "around then"}</span>
                <span className="muted">{dayText(a.day)} </span>
                {a.url ? <a href={a.url} target="_blank" rel="noreferrer">{a.text}</a> : a.text}
                {a.source ? <span className="muted"> ({a.source})</span> : null}
              </li>))}
          </ul>) : <p className="muted" style={{ margin: "4px 0" }}>Nothing the app keeps for {name} between {c.made_from} and {c.made_to}.</p>}
        <p className="muted" style={{ margin: "4px 0" }}>Items marked "input" feed this model; the rest happened around then and are not claimed as causes.</p>
        <button className="link" onClick={ask}>Ask AI to explain this change</button>
      </div>
    </div>
  );
}

function KindCard({ fam, k, name }: { fam: string; k: Kind; name: string }) {
  const [open, setOpen] = useState<number | null>(null);
  const lt = k.latest;
  return (
    <div className="card" style={{ margin: 0 }}>
      <h4 style={{ margin: "0 0 2px" }}>{k.label}</h4>
      {lt ? <div><b style={{ fontSize: 22 }}>{fmt(lt.value, fam)}</b>
        {fam === "fighting" && lt.lo != null && lt.hi != null ? <span className="small muted"> range {fmt(lt.lo, fam)} to {fmt(lt.hi, fam)}</span> : null}
        <span className="small muted"> · for {lt.origin}, made {dayText(lt.made)}</span></div>
        : <div className="small muted">{NONE[fam]}</div>}
      {k.past ? <div style={{ marginTop: 6 }}>
        <div className="small"><b>{k.past.head}</b>{k.past.sub ? <span className="muted"> · {k.past.sub}</span> : null}</div>
        {k.past.strip ? <StripBar s={k.past.strip} /> : null}
      </div> : null}
      {(k.calls.length || k.backcast.length) ? <div style={{ marginTop: 6 }}><div className="small muted">The forecast over time</div><Line k={k} fam={fam} /></div> : null}
      {k.changes.length ? (
        <div style={{ marginTop: 6 }}>
          <div className="small muted">Changes, newest first</div>
          <ul className="small" style={{ margin: "2px 0", paddingLeft: 16 }}>
            {k.changes.map((c, i) => (
              <li key={i} style={{ margin: "3px 0" }}>
                <b>{c.made_to}</b> {fmt(c.from, fam)} → {fmt(c.to, fam)}{c.reason ? <span>: {c.reason}</span> : null}{" "}
                <button className="link" onClick={() => setOpen(open === i ? null : i)}>{open === i ? "hide" : "why"}</button>
                {open === i ? <WhyMoved c={c} fam={fam} name={name} label={k.label} /> : null}
              </li>))}
          </ul>
        </div>) : lt ? <div className="small muted" style={{ marginTop: 6 }}>No changes kept yet; the app keeps each call that moves from now on.</div> : null}
    </div>
  );
}

export function TroubleStoryBody({ entity, name }: { entity: string; name: string }) {
  const [d, setD] = useState<Story | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { setD(null); setErr(null); get<Story>(`/outlook/trouble/story/${entity}`).then(setD).catch((e) => setErr(String(e).slice(0, 200))); }, [entity]);
  if (err) return <p className="small tone-bad">Could not load: {err}</p>;
  if (!d) return <p className="small muted">Gathering {name}&apos;s past and how its forecasts moved…</p>;
  const shown = KINDS.filter((f) => d.kinds[f] && (d.kinds[f].latest || d.kinds[f].past));
  if (!shown.length) return <p className="small muted">Nothing to show for {name}: no trouble forecasts and no past record in the figures held.</p>;
  return (
    <div style={{ display: "grid", gap: 12, gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 320px), 1fr))" }}>
      {shown.map((f) => <KindCard key={f} fam={f} k={d.kinds[f]} name={name} />)}
    </div>
  );
}

export default function TroubleStory({ entity, name }: { entity: string; name: string }) {
  const title = `Trouble, then and now: ${name}`;
  return (
    <div className="card">
      <div className="card-head"><h3>{title}</h3>
        <CardAsk onAsk={() => openAsk({ title, entity, parts: [{ key: "about", kind: "description", label: "What the card shows",
          text: "For each kind of trouble (economy shrinks, recession, currency crash, CrisisWatch worse, coup attempt, protest wave, deaths in fighting, fighting starts, big quake): the country's own past, the app's forecast over time and why each forecast moved." }] })} /></div>
      <TroubleStoryBody entity={entity} name={name} />
      <p className="caption">Past records come from the same figures the models learn from. The dotted line is today&apos;s model run on past months
        (a back-cast, never scored); the solid line is what the app said at the time. <Link href="/outlook?tab=trouble">All countries on Forecasts &gt; Trouble ahead</Link>.</p>
    </div>
  );
}
