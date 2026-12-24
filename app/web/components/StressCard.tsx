"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import CardAsk from "@/components/CardAsk";
import { TroubleStoryBody } from "@/components/outlook/TroubleStory";
import { Breakdown, GroupBar, GroupKey, ScoreStrip } from "@/components/stress/StressParts";
import { PressuresBody } from "@/components/wars/PressuresCard";
import { openAsk } from "@/lib/ai";
import { get } from "@/lib/api";
import { useSettings } from "@/lib/settings";
import { GROUP_COLOUR, partValue, stressApi, stressColour, type StressOne, type StressPastOne } from "@/lib/stress";
import { textIn } from "@/lib/look";

// "Trouble here": one country card with four views of the same thing, so the country page does not stack three
// cards that overlap. Now = Stress now (what is happening, part by part); Building up = the pressures over time
// against fighting; Ahead = the app's forecasts of each kind of trouble and what pushes them; Past = each kind's
// record and how the forecasts moved.

type Tab = "now" | "building" | "ahead" | "past";
type Cell = { value: number; usual: number | null; kind: string | null; grade_label: string;
  reasons?: { k: string; label: string; show: string | null; push: number }[] };
type TroubleReply = { rows: ({ entity: string } & Record<string, unknown>)[]; about?: Record<string, { what: string; from: string }> };
const KINDS: [string, string][] = [["downturn", "Economy shrinks next year"], ["recession", "Recession in 12 months"],
  ["currency_crash", "Currency loses 25% in 12 months"], ["crisis", "CrisisWatch worse next month"], ["coup", "Coup attempt in 12 months"],
  ["protest_wave", "Protest wave in 3 months"], ["fighting", "Deaths in fighting next month"], ["fighting_start", "Fighting starts in 6 months"],
  ["quake", "Big quake nearby next month"]];

function Ahead({ entity, name }: { entity: string; name: string }) {
  const [d, setD] = useState<TroubleReply | null>(null);
  const [err, setErr] = useState(false);
  useEffect(() => { get<TroubleReply>("/outlook/trouble", { since: 30 }).then(setD).catch(() => setErr(true)); }, []);
  if (err) return <p className="small muted">Could not read the forecasts.</p>;
  if (!d) return <p className="small muted">Gathering the latest calls…</p>;
  const row = d.rows.find((r) => r.entity === entity);
  const cells = KINDS.map(([k, l]) => [k, l, row?.[k] as Cell | undefined] as const).filter(([, , c]) => c);
  if (!cells.length) return <p className="small muted">No trouble forecasts for {name} yet.</p>;
  return (
    <div className="small">
      <table className="summary-table">
        <thead><tr><th>Kind of trouble</th><th className="num">Now</th><th className="num">Usual</th><th>Pushed most by</th></tr></thead>
        <tbody>{cells.map(([k, l, c]) => {
          const f = (v: number) => k === "fighting" ? Math.round(v).toLocaleString() : `${Math.round(100 * v)}%`;
          return (
            <tr key={k}><td title={d.about?.[k]?.what}>{l}</td><td className="num"><b>{f(c!.value)}</b></td>
              <td className="num muted">{c!.usual != null ? f(c!.usual) : "–"}</td>
              <td className="muted">{(c!.reasons ?? []).slice(0, 2).map((x) => `${x.label.replace(/ \((score|log|log ratio)\)$/, "")} ${x.push > 0 ? "+" : ""}${x.push}${k === "fighting" ? "" : " pts"}`).join("; ") || "–"}</td></tr>);
        })}</tbody>
      </table>
      <p className="caption">Chances from the app&apos;s own models, each graded on its past calls. Pushes are against the average country with the same model.
        {" "}<Link href="/outlook?tab=trouble">Every country on Forecasts &gt; Trouble ahead</Link>.</p>
    </div>
  );
}

function StressPastMini({ entity }: { entity: string }) {
  const [p, setP] = useState<StressPastOne | null>(null);
  useEffect(() => { stressApi.pastOne(entity).then(setP).catch(() => setP(null)); }, [entity]);
  if (!p || !p.scores.length) return null;
  const hi = p.scores.filter((v) => v >= 5).length;
  const w = p.scores.indexOf(Math.max(...p.scores));
  return (
    <div className="small" style={{ marginBottom: 10 }}>
      <b>Stress now, month by month since {p.months[0].slice(0, 4)}</b>
      <span className="muted"> · {hi} month{hi === 1 ? "" : "s"} at 5 or more · worst {p.months[w]} ({p.scores[w].toFixed(1)})</span>
      <ScoreStrip v={p.scores} labels={p.months} height={26} />
      <Link href={`/stress?view=past`} className="small">Every country&apos;s past →</Link>
    </div>
  );
}

export default function StressCard({ entity, name }: { entity: string; name: string }) {
  const settings = useSettings();
  const [tab, setTab] = useState<Tab>("now");
  const [all, setAll] = useState(false);
  const [d, setD] = useState<StressOne | null>(null);
  useEffect(() => {
    let live = true;
    stressApi.one(entity).then((r) => live && setD(r)).catch(() => live && setD(null));
    return () => { live = false; };
  }, [entity]);
  // A link to #trouble or #pressures (the old cards) opens the matching view.
  useEffect(() => {
    const h = typeof window !== "undefined" ? window.location.hash : "";
    if (h === "#trouble") setTab("past");
    else if (h === "#pressures") setTab("building");
  }, []);
  const r = d?.row;
  const pressuresOn = settings.pressures_on !== false;
  const ask = () => openAsk({ title: `Trouble here: ${name}`, entity, parts: [
    { key: "about", kind: "description", label: "What the card shows",
      text: "Stress now (a 0-10 score of what is happening, part by part), the pressures building up, the app's forecasts of each kind of trouble and the country's past record." },
    ...(r && d ? [{ key: "stress", kind: "data" as const, label: "Stress now and its parts",
      text: `Score ${r.score} (#${r.rank} of ${d.of}), ${r.week_change >= 0 ? "+" : ""}${r.week_change} on a week before.\n`
        + d.parts.map((p) => { const c = r.parts[p.id]; return `${p.name}: ${partValue(p.id, c?.value ?? null, c?.shown)} (${c?.score == null ? "no figure" : `${c.score}/10, +${(c.points ?? 0).toFixed(2)} pts`}; ${p.source}, ${p.upto})`; }).join("\n")
        + (r.jumping.length ? `\nJumped this week: ${r.jumping.join(", ")}` : "") }] : [])] });
  return (
    <div className="card" id="stress">
      <span id="trouble" /><span id="pressures" />
      <div className="card-head">
        <h3>Trouble here</h3>
        <CardAsk onAsk={ask} />
        <Link href={`/stress?pick=${entity}`} className="small">Every country →</Link>
      </div>
      <div className="seg" role="tablist" style={{ marginBottom: 8 }}>
        {([["now", "Now"], ["building", "Building up"], ["ahead", "Ahead"], ["past", "Past"]] as [Tab, string][])
          .filter(([t]) => t !== "building" || pressuresOn)
          .map(([t, l]) => <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? "on" : ""} onClick={() => setTab(t)}>{l}</button>)}
      </div>
      {tab === "now" && (!d ? <p className="small muted">Working it out…</p> : !r ? <p className="small muted">Nothing recorded for {name} in the parts the score uses.</p> : (
        <>
          <div className="stress-head">
            <span className="stress-score" style={{ color: textIn(stressColour(r.score)) }}>{r.score.toFixed(1)}</span>
            <span className="small">out of 10 · #{r.rank} of {d.of} countries · {r.week_change > 0 ? "+" : ""}{r.week_change.toFixed(1)} on a week before · {r.known} of {r.of} parts
              {r.together && <span className="stress-flag" title={`${r.jumping.length} parts jumped this week`}>{r.jumping.length} jumping together</span>}</span>
          </div>
          <GroupBar r={r} groups={d.groups} width="100%" height={12} />
          <div style={{ margin: "4px 0 6px" }}><GroupKey groups={d.groups} values={r.groups} /></div>
          {!all && <div className="stress-top">
            {[...d.parts].sort((a, b) => (r.parts[b.id]?.points ?? -1) - (r.parts[a.id]?.points ?? -1)).slice(0, 4).map((p) => {
              const c = r.parts[p.id];
              return (
                <div key={p.id} className="stress-top-row" title={`${p.about} (${p.source}; ${p.upto})`}>
                  <span className="small">{p.name}{r.jumping.includes(p.id) && <b style={{ color: "var(--bad)" }}> ↑ this week</b>}</span>
                  <span className="stress-bar"><span style={{ width: `${(c?.score ?? 0) * 10}%`, background: GROUP_COLOUR[p.group] ?? "#999" }} /></span>
                  <span className="small muted">{partValue(p.id, c?.value ?? null, c?.shown)} · +{(c?.points ?? 0).toFixed(2)} points</span>
                </div>);
            })}
          </div>}
          <button className="link small" onClick={() => setAll(!all)}>{all ? "Show less" : `Show all ${d.parts.length} parts, sources and dates ▸`}</button>
          {all && <Breakdown r={r} w={d} name={name} />}
          <div style={{ marginTop: 8 }}><div className="small muted">Last {r.weeks.length} weeks</div><ScoreStrip v={r.weeks} labels={d.week_ends} height={30} /></div>
          <p className="small muted" style={{ marginTop: 6 }}>Our own score of what is happening now: {d.parts.length} parts in {d.groups.length} groups, each on a 0 to 10 scale and weighted. A rough signal to look closer, not a forecast; see Ahead for chances.</p>
        </>))}
      {tab === "building" && pressuresOn && <PressuresBody entity={entity} compact />}
      {tab === "ahead" && <Ahead entity={entity} name={name} />}
      {tab === "past" && <><StressPastMini entity={entity} /><TroubleStoryBody entity={entity} name={name} /></>}
    </div>
  );
}
