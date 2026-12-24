"use client";

// Forecasts > Look back: every call that came due, beside what happened. Biggest surprises first
// (sure and wrong teaches most), the reasons kept when it was made, patterns found in the misses, your
// lesson note on any call, and "then and now": the figures it knew against how things turned out.
import Link from "next/link";
import { useEffect, useState } from "react";
import type { EChartsOption } from "echarts";
import Beside from "@/components/Beside";
import AskButton from "@/components/AskButton";
import { GradeChip } from "@/components/calls/CallCard";
import { PlacePicker, WHO_OPTIONS } from "@/components/calls/ComingUp";
import ScoreHelp, { TIPS } from "@/components/calls/ScoreHelp";
import EChart from "@/components/EChart";
import Flag from "@/components/Flag";
import Fold from "@/components/Fold";
import { toast } from "@/lib/ai";
import { cssVar } from "@/lib/colors";
import { countText, dayText } from "@/lib/format";
import { useRows } from "@/lib/rows";
import { actualWords, type Back, type Call, callForAI, calls, callWords, type Held, num, type Then, usualWords } from "@/lib/calls";

const CAUSES: Record<string, string> = { units: "Units slip", stale: "Stale figures", surprise: "Surprise", bug: "Bug", data: "Data revised", other: "Other" };

export function CauseChip({ c }: { c: Pick<Call, "cause" | "cause_by"> }) {
  if (!c.cause) return null;
  return <span className={`cause-chip ${c.cause}`} title={c.cause_by === "you" ? "Your tag" : "The app's guess at the cause; open the row to change it"}>
    {CAUSES[c.cause] ?? c.cause}{c.cause_by === "app" ? "?" : ""}</span>;
}

function HeldList({ held }: { held: Held[] }) {
  if (!held.length) return null;
  return (
    <details className="card">
      <summary><b>Held, not logged ({held.length})</b> <span className="muted small">{TIPS.held}</span></summary>
      <table className="summary-table">
        <thead><tr><th>When</th><th>Forecast</th><th>Place</th><th>For</th><th className="num">Value</th><th>Why it was held</th></tr></thead>
        <tbody>{held.map((h, i) => (
          <tr key={i}><td className="small nowrap">{dayText(h.held_at)}</td><td>{h.who.replace("App · ", "")} <span className="muted small">{h.measure}</span></td>
            <td>{h.name}</td><td>{h.target}</td><td className="num">{h.value === null ? "–" : num(h.value)}</td><td className="small">{h.reason}</td></tr>
        ))}</tbody>
      </table>
    </details>
  );
}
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
  const { rows, more } = useRows(d?.calls ?? [], { step: 40, what: "calls", again: `${days}|${place}|${topic}|${who}|${outcome}|${sort}|${cause}` });
  if (err) return <p className="error">{err}</p>;
  const settled = d ? d.right + d.wrong : 0;
  const here = d?.calls.find((c) => c.id === open) ?? d?.calls[0];
  const causes = Object.entries(d?.causes ?? {}).sort((a, b) => b[1] - a[1]);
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
            <span><b>{countText(d.total)}</b> came due</span>
            <span className="tone good"><b>{countText(d.right)}</b> right</span>
            <span className="tone bad"><b>{countText(d.wrong)}</b> wrong</span>
            <span><b>{countText(d.waiting)}</b> waiting for figures</span>
            {settled > 0 && <span>Right <b>{Math.round((100 * d.right) / settled)}%</b> of the time</span>}
            {d.beat_usual !== null && <span>Beat the simple guess <b>{Math.round(100 * d.beat_usual)}%</b> of {countText(d.beat_n)}</span>}
          </div>
          <Beside name="Calls that came due" head={<>
            <div className="chips-row small">
              <select value={outcome} onChange={(e) => { setOutcome(e.target.value); if (e.target.value !== "wrong") setCause(""); }} aria-label="Show which calls">
                <option value="settled">Right and wrong</option><option value="wrong">Wrong only</option><option value="right">Right only</option>
                <option value="waiting">Still waiting for figures</option><option value="">All, waiting too</option></select>
              <select value={sort} onChange={(e) => setSort(e.target.value)} aria-label="Sort the calls">
                <option value="surprise">Biggest surprise first</option><option value="newest">Newest first</option><option value="noted">With a lesson first</option></select>
            </div>
            {outcome !== "right" && outcome !== "waiting" && causes.length > 0 && <div className="chips-row small"><span className="muted">Misses by cause</span>
              {causes.map(([k, n]) => <button key={k} className={`chip${cause === k ? " on" : ""}`} aria-pressed={cause === k} onClick={() => { setCause(cause === k ? "" : k); if (cause !== k) setOutcome("wrong"); }}>{CAUSES[k] ?? k} {n}</button>)}</div>}
          </>} list={!d.calls.length ? (
            <p className="small">Nothing came due {days < 36500 ? "in this time" : "yet"}. Calls are saved when they are made and
              checked here once their figures are out. <Link href="/predictions?tab=coming">See what is coming up</Link>.</p>
          ) : (
            <>
              <table className="small click-rows fits"><tbody>{rows.map((c) => (
                <tr key={c.id} className={c.id === here?.id ? "on" : ""} onClick={() => setOpen(c.id)}>
                  <td><button className="link" aria-pressed={c.id === here?.id}>{c.question}</button>
                    <div className="muted">Said <b>{callWords(c)}</b>{c.result ? <>, came <b>{actualWords(c)}</b></> : null} · due {dayText(c.due, { year: "auto" })}{c.note ? " · lesson noted" : ""}</div></td>
                  <td className="num"><Outcome c={c} /></td></tr>))}</tbody></table>
              {more}
              {d.shown > d.calls.length && <p className="muted small">The first {d.calls.length} of {countText(d.shown)}. Narrow by place, topic or outcome for the rest.</p>}
            </>
          )}>
            {here ? <div className="card" key={here.id}>
              <div className="card-head"><h3>{here.entity && <Flag id={here.entity} />} {here.question}</h3><Outcome c={here} /></div>
              <p>Said <b>{callWords(here, true)}</b>{here.result ? <>, came <b>{actualWords(here)}</b></> : null}, due {dayText(here.due)}.
                <span className="muted small"> {[here.who, usualWords(here), here.beat_usual === undefined ? "" : here.beat_usual ? "beat the simple guess" : "the simple guess was nearer"].filter(Boolean).join(" · ")}</span> <CauseChip c={here} /></p>
              <Detail c={here} names={d.names} saved={() => setTick(tick + 1)} />
            </div> : <div className="card"><p className="small muted">Pick a call to see the figures it knew, why it was made and what to learn from it.</p></div>}
          </Beside>
          {d.patterns.length > 0 && (
            <div className="card call-patterns">
              <h3>Patterns in the misses</h3>
              <ul>{d.patterns.map((p, i) => <li key={i}><b>{p.who}:</b> {p.text}</li>)}</ul>
              <p className="caption">Found in every scored call so far (at least 8 per model or forecaster), not just this list.</p>
            </div>
          )}
          <HeldList held={d.held ?? []} />
          <div className="card"><Fold head={<b>How calls are judged</b>}>
            <p className="small">A chance call is right when the side given 50% or more happened; a number is right when it landed inside the
              likely range (8 times in 10 is the aim). Surprise is how far off it was for how sure it was, so a confident miss tops the list.
              Figures are as they stand today, so revisions since a call was made count against it.</p>
            <p className="small">Each miss has a likely cause: <b>Units slip</b> (10 times or more away on a level figure), <b>Stale figures</b> (made from figures older than that kind
              of forecast allows) or <b>Surprise</b> (the world did something the figures did not show). A tag with ? is the app&apos;s guess; set your own beside the call.</p>
            <ScoreHelp only={["Surprise", "Held by the guard checks", "Inside the 80% range", "Brier score (chances)"]} /></Fold></div>
        </>
      )}
    </>
  );
}

const Outcome = ({ c }: { c: Call }) => <span className={`grade-chip ${c.result === "right" ? "proven" : c.result ? "weak" : "new"}`}>{c.result === "right" ? "Right" : c.result ? "Wrong" : "Waiting"}</span>;

function Detail({ c, names, saved }: { c: Call; names: Record<string, string>; saved: () => void }) {
  const [note, setNote] = useState(c.note ?? "");
  const [busy, setBusy] = useState(false);
  const [cause, setCause] = useState(c.cause_by === "you" ? c.cause ?? "" : "");
  const [t, setT] = useState<Then | null>(null);
  useEffect(() => { calls.then(c.id).then(setT).catch(() => setT({ call: c, unit: null, points: [], split: null, target: null, note: "" })); }, [c.id]);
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
        <p className="small">Made {dayText(c.made)} by {c.who} · <GradeChip g={c.grade} c={c} /> <span className="muted">{c.grade.text}</span></p>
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

