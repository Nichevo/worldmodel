"use client";

// Predictions > Look back: every call that came due, beside what happened. Biggest surprises first
// (sure and wrong teaches most), the reasons kept when it was made, patterns found in the misses, your
// lesson note on any call, and "then and now": the figures it knew against how things turned out.
import Link from "next/link";
import { useEffect, useState } from "react";
import type { EChartsOption } from "echarts";
import AskButton from "@/components/AskButton";
import { GradeChip } from "@/components/calls/CallCard";
import { PlacePicker, WHO_OPTIONS } from "@/components/calls/ComingUp";
import ScoreHelp, { TIPS } from "@/components/calls/ScoreHelp";
import EChart from "@/components/EChart";
import Flag from "@/components/Flag";
import { toast } from "@/lib/ai";
import { actualWords, type Back, type Call, callForAI, calls, callWords, type Held, num, type Then, usualWords } from "@/lib/calls";

const CAUSES: Record<string, string> = { units: "Units slip", stale: "Stale figures", surprise: "Surprise", bug: "Bug", data: "Data revised", other: "Other" };

export function CauseChip({ c }: { c: Pick<Call, "cause" | "cause_by"> }) {
  if (!c.cause) return null;
  return <span className={`cause-chip ${c.cause}`} title={c.cause_by === "you" ? "Your tag" : "The app's guess at the cause; open the row to change it"}>
    {CAUSES[c.cause] ?? c.cause}{c.cause_by === "app" ? "?" : ""}</span>;
}

function Misses({ d, cause, setCause, pick }: { d: Back; cause: string; setCause: (c: string) => void; pick: (id: string) => void }) {
  if (!d.misses?.length) return null;
  const cs = Object.entries(d.causes ?? {}).sort((a, b) => b[1] - a[1]);
  return (
    <div className="card">
      <h3 style={{ marginTop: 0 }}>Biggest misses <span className="muted small">the most surprising wrong calls, with their likely cause</span></h3>
      <div className="chips-row small">
        <span>By cause:</span>
        <button className={!cause ? "on" : ""} aria-pressed={!cause} onClick={() => setCause("")}>All</button>
        {cs.map(([k, n]) => <button key={k} className={cause === k ? "on" : ""} aria-pressed={cause === k} onClick={() => setCause(k)}>{CAUSES[k] ?? k} {n}</button>)}
      </div>
      <table className="summary-table">
        <thead><tr><th>Call</th><th className="num">Said</th><th className="num">Came</th><th className="num">Surprise</th><th>Cause</th></tr></thead>
        <tbody>{d.misses.map((c) => (
          <tr key={c.id} onClick={() => pick(c.id)} style={{ cursor: "pointer" }}>
            <td>{c.entity && <Flag id={c.entity} />} {c.question}<div className="small muted">{c.who}</div></td>
            <td className="num">{callWords(c)}</td><td className="num">{actualWords(c)}</td>
            <td className="num">{c.surprise?.toFixed(1)}</td><td><CauseChip c={c} /></td>
          </tr>
        ))}</tbody>
      </table>
      <p className="caption">Bot makers in the Metaculus contests said their biggest losses came from bugs, so each miss is tagged: <b>Units slip</b> (10 times
        or more away on a level figure), <b>Stale figures</b> (made from figures older than that kind of forecast allows) or <b>Surprise</b> (the world
        did something the figures did not show). A tag with ? is the app&apos;s guess; open a call below to set your own.</p>
    </div>
  );
}

function HeldList({ held }: { held: Held[] }) {
  if (!held.length) return null;
  return (
    <details className="card">
      <summary><b>Held, not logged ({held.length})</b> <span className="muted small">{TIPS.held}</span></summary>
      <table className="summary-table">
        <thead><tr><th>When</th><th>Forecast</th><th>Place</th><th>For</th><th className="num">Value</th><th>Why it was held</th></tr></thead>
        <tbody>{held.map((h, i) => (
          <tr key={i}><td className="small">{h.held_at.slice(0, 10)}</td><td>{h.who.replace("App · ", "")} <span className="muted small">{h.measure}</span></td>
            <td>{h.name}</td><td>{h.target}</td><td className="num">{h.value === null ? "–" : num(h.value)}</td><td className="small">{h.reason}</td></tr>
        ))}</tbody>
      </table>
    </details>
  );
}
import { cssVar } from "@/lib/colors";

const PERIODS: [number, string][] = [[7, "Last week"], [90, "Last 3 months"], [365, "Last year"], [36500, "All"]];

export default function LookBack() {
  const [days, setDays] = useState(90);
  const [place, setPlace] = useState("key");
  const [topic, setTopic] = useState("");
  const [who, setWho] = useState("");
  const [outcome, setOutcome] = useState("settled");
  const [sort, setSort] = useState("surprise");
  const [cause, setCause] = useState("");
  const [d, setD] = useState<Back | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    calls.back({ days, place, topic: topic || undefined, who: who || undefined, outcome: outcome || undefined, sort, limit: 300, cause: cause || undefined })
      .then((x) => { if (live) { setD(x); setErr(null); } }).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [days, place, topic, who, outcome, sort, tick, cause]);
  if (err) return <p className="error">{err}</p>;
  const settled = d ? d.right + d.wrong : 0;
  return (
    <>
      <div className="chips-row small">
        <div className="seg" role="group" aria-label="How far back">
          {PERIODS.map(([n, label]) => <button key={n} className={days === n ? "on" : ""} aria-pressed={days === n} onClick={() => setDays(n)}>{label}</button>)}
        </div>
        <PlacePicker place={place} setPlace={setPlace} />
        <select value={topic} onChange={(e) => setTopic(e.target.value)} aria-label="Topic"><option value="">Every topic</option>
          {Object.entries(d?.topics ?? {}).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
        <select value={who} onChange={(e) => setWho(e.target.value)} aria-label="Whose">{WHO_OPTIONS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
      </div>
      {!d ? <p className="muted">Loading…</p> : (
        <>
          <div className="call-tally">
            <span><b>{d.total.toLocaleString()}</b> came due</span>
            <span className="tone good"><b>{d.right.toLocaleString()}</b> right</span>
            <span className="tone bad"><b>{d.wrong.toLocaleString()}</b> wrong</span>
            <span><b>{d.waiting.toLocaleString()}</b> waiting for figures</span>
            {settled > 0 && <span>Right <b>{Math.round((100 * d.right) / settled)}%</b> of the time</span>}
            {d.beat_usual !== null && <span>Beat the simple guess <b>{Math.round(100 * d.beat_usual)}%</b> of {d.beat_n.toLocaleString()}</span>}
          </div>
          <Misses d={d} cause={cause} setCause={(k) => { setCause(k); if (k) setOutcome("wrong"); }} pick={(id) => setOpen(id)} />
          <HeldList held={d.held ?? []} />
          {d.patterns.length > 0 && (
            <div className="card call-patterns">
              <h3>Patterns in the misses</h3>
              <ul>{d.patterns.map((p, i) => <li key={i}><b>{p.who}:</b> {p.text}</li>)}</ul>
              <p className="caption">Found in every scored call so far (at least 8 per model or forecaster), not just this list.</p>
            </div>
          )}
          <div className="card" style={{ overflowX: "auto" }}>
            <div className="chips-row small">
              <b>Every call</b>
              <select value={outcome} onChange={(e) => setOutcome(e.target.value)} aria-label="Show which calls">
                <option value="settled">Right and wrong</option><option value="wrong">Wrong only</option><option value="right">Right only</option>
                <option value="waiting">Still waiting for figures</option><option value="">All, waiting too</option></select>
              <select value={sort} onChange={(e) => setSort(e.target.value)} aria-label="Sort the calls">
                <option value="surprise">Biggest surprise first</option><option value="newest">Newest first</option><option value="noted">With a lesson first</option></select>
              {cause && <button className="on" aria-pressed onClick={() => setCause("")} title="Show every cause again">{CAUSES[cause] ?? cause} only ×</button>}
            </div>
          {!d.calls.length ? (
            <p>Nothing came due {days < 36500 ? "in this time" : "yet"}. Calls are saved when they are made and
              checked here once their figures are out. <Link href="/predictions?tab=coming">See what is coming up</Link>.</p>
          ) : (
            <>
              <table className="summary-table call-back">
                <thead><tr><th>Due</th><th>What we thought</th><th>What happened</th><th>Result</th><th>Why we thought it</th><th>Lesson</th></tr></thead>
                <tbody>{d.calls.map((c) => (
                  <Row key={c.id} c={c} names={d.names} open={open === c.id} toggle={() => setOpen(open === c.id ? null : c.id)} saved={() => setTick(tick + 1)} />
                ))}</tbody>
              </table>
              {d.shown > d.calls.length && <p className="muted small">The first {d.calls.length} of {d.shown.toLocaleString()}; narrow by place, topic or outcome.</p>}
            </>
          )}
          </div>
          <p className="caption">A chance call is right when the side given 50% or more happened; a number is right when it landed inside the
            likely range (8 times in 10 is the aim). Surprise: how far off it was for how sure it was, so a confident miss tops the list.
            Figures are as they stand today, so revisions since a call was made count against it.</p>
          <ScoreHelp only={["Surprise", "Held by the guard checks", "Inside the 80% range", "Brier score (chances)"]} />
        </>
      )}
    </>
  );
}

function Row({ c, names, open, toggle, saved }: { c: Call; names: Record<string, string>; open: boolean; toggle: () => void; saved: () => void }) {
  return (
    <>
      <tr className={`call-row${open ? " open" : ""}`} onClick={toggle} style={{ cursor: "pointer" }} aria-expanded={open}>
        <td className="small" style={{ whiteSpace: "nowrap" }}>{c.due}</td>
        <td>{c.entity && <Flag id={c.entity} />} {c.question}<div className="small"><b>{callWords(c, true)}</b>
          {usualWords(c) && <span className="muted"> · {usualWords(c)}</span>}<span className="muted"> · {c.who}</span></div></td>
        <td><b>{actualWords(c)}</b></td>
        <td>{c.result ? <span className={`grade-chip ${c.result === "right" ? "proven" : "weak"}`}>{c.result === "right" ? "Right" : "Wrong"}</span>
          : <span className="grade-chip new">Waiting</span>} <CauseChip c={c} />
          {c.beat_usual !== undefined && <div className="small muted">{c.beat_usual ? "beat the simple guess" : "simple guess was nearer"}</div>}</td>
        <td className="small muted">{c.why.length ? c.why.slice(0, 2).join("; ") : "–"}{c.why.length > 2 ? "…" : ""}</td>
        <td className="small">{c.note ?? <span className="muted">Add a note</span>}</td>
      </tr>
      {open && <tr className="call-detail"><td colSpan={6}><Detail c={c} names={names} saved={saved} /></td></tr>}
    </>
  );
}

function Detail({ c, names, saved }: { c: Call; names: Record<string, string>; saved: () => void }) {
  const [note, setNote] = useState(c.note ?? "");
  const [busy, setBusy] = useState(false);
  const [cause, setCause] = useState(c.cause_by === "you" ? c.cause ?? "" : "");
  const [t, setT] = useState<Then | null>(null);
  useEffect(() => { calls.then(c.id).then(setT).catch(() => setT(null)); }, [c.id]);
  const save = () => { setBusy(true); calls.note(c.id, note, c.result === "wrong" ? cause : undefined).then(() => { toast("Lesson saved"); saved(); }).catch((e) => toast(String(e.message || e))).finally(() => setBusy(false)); };
  return (
    <div className="call-detail-grid">
      <div>
        <h4>Then and now</h4>
        {t && t.points.length > 1 ? <EChart option={() => thenOption(t)} height={240} label={`${c.question}: the figures it knew, and since`} />
          : <p className="muted small">{t ? (t.error ? `No chart: ${t.error}` : "No figures to draw for this one.") : "Loading…"}</p>}
        {t && t.points.length > 1 && <p className="caption">Solid: the figures up to when the call was made. Thin: since. The blue mark is the call, with its likely range. {t.note}</p>}
      </div>
      <div>
        <h4>Why we thought it</h4>
        {c.why.length ? <ul className="small">{c.why.map((w, i) => <li key={i}>{w}</li>)}</ul> : <p className="muted small">No reasons were kept for this one (calls saved before December 2026 have none).</p>}
        <p className="small">Made {c.made} by {c.who} · <GradeChip g={c.grade} c={c} /> <span className="muted">{c.grade.text}</span></p>
        {c.members?.length ? <p className="small">Team: {c.members.map((m) => `${m.who} ${callWords({ ...c, value: m.value })}${m.weight ? ` (${Math.round(100 * m.weight)}%)` : " (left out)"}`).join("; ")}</p> : null}
        {c.result === "wrong" && (
          <label className="small">What caused the miss?{" "}
            <select value={cause} onChange={(e) => setCause(e.target.value)} aria-label="Cause of the miss">
              <option value="">{`The app's guess${c.cause && c.cause_by === "app" ? `: ${CAUSES[c.cause] ?? c.cause}` : ""}`}</option>
              {Object.entries(CAUSES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </label>
        )}
        <h4>Lesson</h4>
        <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} style={{ width: "100%" }}
          placeholder="What would have made this call better? What to watch next time?" aria-label="Lesson note" />
        <div className="chips-row small">
          <button onClick={save} disabled={busy || (note === (c.note ?? "") && cause === (c.cause_by === "you" ? c.cause ?? "" : ""))}>{busy ? "Saving…" : "Save the lesson"}</button>
          <AskButton title={`Suggest a lesson: ${c.question}`} entity={c.entity ?? undefined} parts={() => [
            { key: "description", kind: "description", label: "What to do", text: "This prediction came due. Compare what was expected, why, and what happened. Suggest in two or three short sentences what the lesson is, and what to watch next time. Say plainly if it was just bad luck." },
            { key: "data", kind: "data", label: "The call", text: callForAI(c, names) },
            ...(t && t.points.length ? [{ key: "figures", kind: "data" as const, label: "The figures", text: t.points.map(([x, v]) => `${x}: ${v}`).join("\n") }] : []),
          ]} />
          <Link href={c.href} className="small">Open its page</Link>
        </div>
      </div>
    </div>
  );
}

function thenOption(t: Then): EChartsOption {
  const chance = t.unit === "chance";
  const k = (v: number) => (chance ? 100 * v : v);
  const xs = Array.from(new Set([...t.points.map((p) => p[0]), ...(t.target ? [t.target] : [])])).sort();
  const split = t.split ?? "";
  const before = t.points.filter((p) => p[0] <= split).map((p) => [p[0], k(p[1])]);
  const after = t.points.filter((p) => p[0] >= (before.length ? before[before.length - 1][0] as string : "")).map((p) => [p[0], k(p[1])]);
  const c = t.call;
  const val = typeof c.value === "number" ? k(c.value) : null;
  const ink = cssVar("--ink"), muted = cssVar("--muted"), acc = cssVar("--series-1");
  const series: EChartsOption["series"] = [
    { type: "line", name: "Known when made", data: before, showSymbol: false, lineStyle: { color: ink, width: 2 }, itemStyle: { color: ink } },
    { type: "line", name: "Since", data: after, showSymbol: false, lineStyle: { color: muted, width: 1.5 }, itemStyle: { color: muted } },
  ];
  if (t.target && val !== null && c.kind !== "date") {
    if (c.lo !== null && c.hi !== null) series.push({ type: "line", name: "Likely range", data: [[t.target, k(c.lo)], [t.target, k(c.hi)]],
      showSymbol: false, lineStyle: { color: acc, width: 6, opacity: 0.35 }, itemStyle: { color: acc } });
    series.push({ type: "scatter", name: "The call", data: [[t.target, val]], symbolSize: 11, itemStyle: { color: acc } });
  }
  return {
    backgroundColor: "transparent", animation: false,
    grid: { left: 8, right: 16, top: 28, bottom: 8, containLabel: true },
    legend: { top: 0, textStyle: { color: muted } },
    tooltip: { trigger: "axis", valueFormatter: (v) => (typeof v === "number" ? (chance ? `${v.toFixed(0)}%` : num(v, t.unit === "%" ? "%" : null, t.decimals)) : String(v)) },
    xAxis: { type: "category", data: xs, axisLabel: { color: muted }, axisLine: { lineStyle: { color: cssVar("--axis") } } },
    yAxis: { type: "value", scale: !chance, min: chance ? 0 : undefined, max: chance ? 100 : undefined,
      axisLabel: { color: muted, formatter: chance ? "{value}%" : undefined }, splitLine: { lineStyle: { color: cssVar("--grid") } } },
    series,
  };
}

