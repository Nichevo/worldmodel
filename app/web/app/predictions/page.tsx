"use client";

import Grid from "@/components/Grid";
import { FIGURE_OPS, PLACE_CHECKS } from "@/components/whatsnew/Dialogs";
import AiTab from "@/components/calls/AiTab";
import YouVs from "@/components/calls/YouVs";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import AskButton from "@/components/AskButton";
import CountryChoice from "@/components/CountryChoice";
import Calibration from "@/components/calls/Calibration";
import ComingUp from "@/components/calls/ComingUp";
import Disagree from "@/components/calls/Disagree";
import Health from "@/components/calls/Health";
import ScoreHelp from "@/components/calls/ScoreHelp";
import LookBack from "@/components/calls/LookBack";
import EChart from "@/components/EChart";
import ForecastScores from "@/components/ForecastScores";
import Flag from "@/components/Flag";
import PredictDialog from "@/components/PredictDialog";
import { toast } from "@/lib/ai";
import { api } from "@/lib/api";
import { logHistory } from "@/lib/history";
import {
  type BaseRate, calibrationOption, callText, CATEGORY_TEXT, outcomeText, pct, pred, type Prediction, type Preset, type ScoreRow,
  type Watch, WHO_TEXT,
} from "@/lib/predictions";
import { useSettings } from "@/lib/settings";
import ForecastHub from "@/components/ForecastHub";
import ResearchNote from "@/components/ResearchNote";

// Predictions: every call in one place. Coming up (open calls by when they are due, on one card with a
// grade from the record), Look back (what we thought against what happened, with reasons and lessons),
// Track record (the app's models scored against simple guesses, and each forecaster), your log, how
// often things have happened before, and the watchlist.

type Tab = "coming" | "disagree" | "back" | "record" | "ai" | "health" | "log" | "base" | "watchlist";
const TABS: [Tab, string][] = [["coming", "Coming up"], ["disagree", "Where they disagree"], ["back", "Look back"], ["record", "Track record"],
  ["ai", "AI forecaster"], ["health", "Forecast health"], ["log", "Your log"], ["base", "Base rates"], ["watchlist", "Watchlist"]];
// Coming up, Look back and Track record are on the Forecasts strip at the top, so the row under the title
// shows only the rest instead of repeating them.
const IN_HUB: Tab[] = ["coming", "back", "record"];
const INTRO: Record<Tab, string> = {
  coming: "Every prediction still open: the app's own forecasts, your log and crowd sites' chances on your key countries, sorted into when they are due. Each card shows the call against the usual, and a grade earned from its record.",
  disagree: "Questions several voices answer (the app, the IMF, OECD and World Bank, ViEWS, the New York Fed), where they sit furthest apart, each with the team's one best guess.",
  ai: "A local model makes its own forecasts, checked by a critic and run several times, scored like every other forecaster. Test it on past questions it cannot have seen.",
  health: "Is each of the app's forecasts running? When it last made one, whether it has a back-test grade, and any the guard checks held back.",
  back: "Every prediction that came due, beside what happened. Nothing is thrown away: each keeps the reasons it was made for, so you can see what was missed. Add a lesson to any of them.",
  record: "How good each model and forecaster has been. The app's models: made again from the past with only the figures there were then, and the running record since. Forecasters: you, experts and crowd sites, by hit rate and Brier score.",
  log: "Every prediction you add: your own, an expert's, the app's forecasts and crowd sites'. When one comes due the app fills in the outcome where it can see it (an indicator's figure, a crowd question's resolution); otherwise you mark it.",
  base: "Before guessing, how often has it happened before? Coups, recessions, wars, new leaders and crises per country-year, or your own rule on any indicator.",
  watchlist: "Lines to watch: an indicator crossing a level, a crowd question moving fast, an IMF forecast being revised. Alerts show on the Briefing.",
};

function PredictionsView() {
  const router = useRouter();
  const params = useSearchParams();
  const asked = params.get("tab");
  // The tab comes from the address only, so the Forecasts strip above, the menu and links elsewhere all
  // switch it (a copy kept in state stayed on the first tab when the address changed).
  const tab: Tab = asked === "scorecard" ? "record" : TABS.some((t) => t[0] === asked) ? (asked as Tab) : "coming";
  const go = (t: Tab) => router.push(`/predictions?tab=${t}`, { scroll: false });
  const more = TABS.filter(([t]) => !IN_HUB.includes(t));
  useEffect(() => { logHistory({ kind: "page", title: "Predictions", url: "/predictions", detail: "page" }); }, []);
  return (
    <Grid className="sector-page">
      <ForecastHub />
      <div className="title-row"><h1>Predictions</h1>
        <AskButton title={`Predictions: ${TABS.find((t) => t[0] === tab)?.[1]}`} parts={async () => {
          const l = await pred.list();
          return [{ key: "description", kind: "description", label: "What this tab shows", text: INTRO[tab] },
            { key: "data", kind: "data", label: "Your predictions", text: l.items.slice(0, 60).map((p) =>
              `${p.question} | ${p.who} | ${callText(p)} | due ${p.due} | ${p.state}${p.outcome ? ` | outcome ${outcomeText(p)}` : ""}`).join("\n") }];
        }} />
        <span className="spacer" /><Link href="/crowd" className="small">Crowd forecasts</Link></div>
      <div className="seg small" role="tablist" aria-label="More on predictions">{more.map(([t, label]) => <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? "on" : ""} onClick={() => go(t)}>{label}</button>)}</div>
      <p className="ink-2" style={{ marginTop: 0, maxWidth: 860 }}>{INTRO[tab]}</p>
      {tab === "coming" && <ComingUp />}
      {tab === "disagree" && <Disagree />}
      {tab === "back" && <LookBack />}
      {tab === "health" && <Health />}
      {tab === "ai" && <AiTab />}
      {tab === "record" && <RecordTab who={asked === "scorecard" ? "people" : "app"} />}
      {tab === "log" && <LogTab />}
      {tab === "base" && <BaseTab />}
      {tab === "watchlist" && <WatchTab />}
    </Grid>
  );
}

// ----------------------------------------------------------------------------- track record
const SCORECARD_INTRO = "Who has been right: hit rate, Brier score (0 is perfect, 0.25 is a coin toss) and typical miss for you, each expert, the app and each crowd site, and how well calibrated each is.";

function RecordTab({ who: first }: { who: "app" | "people" | "calibration" }) {
  const params = useSearchParams();
  const [who, setWho] = useState<"app" | "people" | "calibration">(params.get("view") === "calibration" ? "calibration" : first);
  const [entity, setEntity] = useState(params.get("e") ?? "NZL");
  const [name, setName] = useState(entity);
  useEffect(() => { api.entity(entity).then((e) => setName(e.short_name || entity)).catch(() => setName(entity)); }, [entity]);
  return (
    <>
      <div className="chips-row small">
        <div className="seg" role="group" aria-label="Whose record">
          <button className={who === "app" ? "on" : ""} aria-pressed={who === "app"} onClick={() => setWho("app")}>The app&apos;s models</button>
          <button className={who === "people" ? "on" : ""} aria-pressed={who === "people"} onClick={() => setWho("people")}>Forecasters</button>
          <button className={who === "calibration" ? "on" : ""} aria-pressed={who === "calibration"} onClick={() => setWho("calibration")}>When it said X%</button>
        </div>
        {who === "app" && <CountryChoice value={entity} onChange={setEntity} />}
      </div>
      {who === "app" ? <><ForecastScores entity={entity} name={name} /><ScoreHelp /></>
        : who === "calibration" ? <Calibration />
        : <><p className="ink-2" style={{ marginTop: 0, maxWidth: 860 }}>{SCORECARD_INTRO}</p><ScoreTab /><YouVs /><ScoreHelp only={["Brier score (chances)", "Brier skill", "Calibration", "Grades"]} /></>}
    </>
  );
}

// ----------------------------------------------------------------------------- log
function LogTab() {
  const [items, setItems] = useState<Prediction[] | null>(null);
  const [whoList, setWhoList] = useState<string[]>([]);
  const [who, setWho] = useState("");
  const [state, setState] = useState("");
  const [category, setCategory] = useState("");
  const [editing, setEditing] = useState<Partial<Prediction> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => pred.list({ who: who || undefined, state: state || undefined, category: category || undefined })
    .then((l) => { setItems(l.items); setWhoList(l.who); }).catch((e) => setError(String(e.message || e))), [who, state, category]);
  useEffect(() => { load(); }, [load]);
  const mark = (p: Prediction, actual: boolean | number | string | null) => pred.outcome(p.id, actual).then(load).catch((e) => toast(String(e.message || e)));
  const remove = (p: Prediction) => { if (window.confirm(`Delete "${p.question}"?`)) pred.remove(p.id).then(load); };
  if (error) return <p className="error">{error}</p>;
  return (
    <>
      <div className="chips-row small">
        <button onClick={() => setEditing({})}>Add a prediction</button>
        <select value={who} onChange={(e) => setWho(e.target.value)} aria-label="Whose"><option value="">Everyone</option>
          {whoList.map((w) => <option key={w} value={w}>{w}</option>)}</select>
        <select value={state} onChange={(e) => setState(e.target.value)} aria-label="State"><option value="">Any state</option>
          <option value="open">Open</option><option value="due">Due, waiting for the outcome</option><option value="settled">Settled</option></select>
        <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category"><option value="">Any category</option>
          {Object.entries(CATEGORY_TEXT).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
        <span className="spacer" /><a href="/api/v1/predictions/export.csv" className="small">Download as CSV</a>
      </div>
      {!items ? <p className="muted">Loading…</p> : !items.length ? (
        <div className="card"><p>No predictions yet. Add one here, press <b>Make a call…</b> in any chart&apos;s menu, <b>Add as a prediction</b> on a forecast,
          or follow a <Link href="/crowd">crowd question</Link> and add its chance.</p></div>
      ) : (
        <div className="card" style={{ overflowX: "auto" }}>
          <table className="summary-table">
            <thead><tr><th>Question</th><th>Who</th><th>Call</th><th>Made</th><th>Due</th><th>Outcome</th><th>Score</th><th /></tr></thead>
            <tbody>{items.map((p) => (
              <tr key={p.id} className={p.state === "due" ? "due" : undefined}>
                <td>{p.entity ? <Flag id={p.entity} /> : null} {p.link ? <a href={p.link} target="_blank" rel="noreferrer">{p.question}</a> : p.question}
                  {p.crowd_key && <> <Link className="small" href={`/crowd/question?key=${p.crowd_key}`}>question</Link></>}
                  {p.why && <div className="small muted">{p.why}</div>}</td>
                <td className="small">{p.who}{p.who_kind !== "you" && <div className="muted">{WHO_TEXT[p.who_kind]}</div>}</td>
                <td>{callText(p)}</td><td className="small">{p.made}</td>
                <td className="small">{p.due}{p.state === "due" && <div className="error">due</div>}</td>
                <td>{p.outcome ? <>{outcomeText(p)}<div className="small muted">{p.outcome.by === "auto" ? "filled in by the app" : "marked by you"}</div></> :
                  p.state === "due" ? <Outcome p={p} mark={mark} /> : <span className="muted">–</span>}</td>
                <td className="small">{p.score?.hit == null ? "" : p.score.hit ? "Right" : "Wrong"}
                  {p.score?.brier != null && <div className="muted">Brier {p.score.brier.toFixed(3)}</div>}
                  {p.score?.miss != null && <div className="muted">Missed by {Number(p.score.miss.toFixed(3))}{p.kind === "date" ? " days" : ""}</div>}</td>
                <td className="small"><span className="chips-row"><button className="link" onClick={() => setEditing(p)}>Edit</button>
                  {p.outcome && <button className="link" onClick={() => mark(p, null)}>Clear outcome</button>}
                  <button className="link" onClick={() => remove(p)}>Delete</button></span></td>
              </tr>))}</tbody>
          </table>
        </div>
      )}
      {editing && <PredictDialog initial={editing} title={editing.id ? "Edit the prediction" : "Add a prediction"} onClose={() => setEditing(null)} onSaved={load} />}
    </>
  );
}

function Outcome({ p, mark }: { p: Prediction; mark: (p: Prediction, a: boolean | number | string) => void }) {
  const [v, setV] = useState("");
  if (p.kind === "binary") return <span className="chips-row small"><button onClick={() => mark(p, true)}>Yes</button><button onClick={() => mark(p, false)}>No</button></span>;
  return (
    <span className="chips-row small">
      <input type={p.kind === "date" ? "date" : "number"} step="any" value={v} onChange={(e) => setV(e.target.value)} aria-label="What happened" style={{ width: 120 }} />
      <button disabled={!v} onClick={() => mark(p, p.kind === "date" ? v : Number(v))}>Save</button>
    </span>
  );
}

// ----------------------------------------------------------------------------- scorecard
function ScoreTab() {
  const [rows, setRows] = useState<ScoreRow[] | null>(null);
  const [days, setDays] = useState(7);
  const [category, setCategory] = useState("");
  const [entity, setEntity] = useState("");
  useEffect(() => { pred.scorecard({ category: category || undefined, entity: entity || undefined })
    .then((r) => { setRows(r.rows); setDays(r.score_days); }).catch(() => setRows([])); }, [category, entity]);
  const option = useCallback(() => calibrationOption((rows ?? []).filter((r) => r.calibration.length)), [rows]);
  if (!rows) return <p className="muted">Loading…</p>;
  return (
    <>
      <div className="chips-row small">
        <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category"><option value="">Every category</option>
          {Object.entries(CATEGORY_TEXT).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
        <CountryChoice value={entity} onChange={setEntity} />
        {entity && <button onClick={() => setEntity("")}>All countries</button>}
      </div>
      {!rows.length ? <div className="card"><p>Nothing settled yet. Scores appear as your predictions come due and crowd questions resolve.</p></div> : (
        <>
          <div className="card" style={{ overflowX: "auto" }}>
            <table className="summary-table">
              <thead><tr><th>Forecaster</th><th>Calls</th><th>Settled</th><th>Right</th><th>Brier score</th><th>Typical miss (numbers)</th></tr></thead>
              <tbody>{rows.map((r) => (
                <tr key={`${r.kind}:${r.name}`}><td>{r.name} <span className="muted small">{WHO_TEXT[r.kind]}</span></td><td>{r.n}</td><td>{r.settled}</td>
                  <td>{r.hit_rate == null ? "–" : `${pct(r.hit_rate)} (${r.hits} of ${r.scored_hits})`}</td>
                  <td>{r.brier == null ? "–" : `${r.brier.toFixed(3)} (${r.brier_n})`}</td>
                  <td>{r.rel_miss == null ? "–" : `${pct(r.rel_miss)} of the outcome`}</td></tr>))}</tbody>
            </table>
            <p className="caption">Crowd sites are scored on their chance {days} days before each yes/no question closed (Settings &gt; Predictions), the last chance
              saved on or before then; so a site counts only on questions the app saw at least that long. Lower Brier is better; always saying 50% scores 0.25.</p>
          </div>
          <div className="card"><h3>Calibration</h3>
            <EChart option={option} height={340} label="Calibration" />
            <p className="caption">Each dot is the calls given about the same chance (in tenths): across, the chance given; up, how often it happened. On the dotted line is
              perfectly calibrated; below it, too sure of yes; above it, too sure of no. Dot size grows with the number of calls.</p></div>
        </>
      )}
      <p className="small ink-2">Published track records to compare with: <a href="https://www.metaculus.com/questions/track-record/" target="_blank" rel="noreferrer">Metaculus</a>,{" "}
        <a href="https://manifold.markets/calibration" target="_blank" rel="noreferrer">Manifold</a>,{" "}
        <a href="https://www.imf.org/en/Publications/WEO" target="_blank" rel="noreferrer">the IMF&apos;s own forecast evaluations</a>.</p>
    </>
  );
}

// ----------------------------------------------------------------------------- base rates
function BaseTab() {
  const [presets, setPresets] = useState<Preset[]>([]);
  const [kinds, setKinds] = useState<{ kind: string; label: string }[]>([]);
  const [q, setQ] = useState<Record<string, string | number | undefined>>({ preset: "coup", start: 1960 });
  const [r, setR] = useState<BaseRate | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [own, setOwn] = useState<"preset" | "event" | "rule">("preset");
  useEffect(() => { pred.presets().then((p) => { setPresets(p.presets); setKinds(p.event_kinds); }).catch(() => undefined); }, []);
  useEffect(() => { setError(null); pred.baseRate(q).then(setR).catch((e) => { setR(null); setError(String(e.message || e)); }); }, [q]);
  const set = (k: string, v: string | number | undefined) => setQ((x) => ({ ...x, [k]: v === "" ? undefined : v }));
  const mode = (m: "preset" | "event" | "rule") => {
    setOwn(m);
    setQ(m === "preset" ? { preset: "coup", start: 1960 } : m === "event" ? { event: "coup", start: 1960, within: 1 }
      : { indicator: "inflation", if_op: "above", if_value: 5, then_op: "below", then_value: 3, within: 2, start: 1960 });
  };
  return (
    <>
      <div className="seg small">{(["preset", "event", "rule"] as const).map((m) => <button key={m} className={own === m ? "on" : ""} onClick={() => mode(m)}>
        {m === "preset" ? "Ready-made" : m === "event" ? "An event" : "A rule on an indicator"}</button>)}{" "}
        <ResearchNote at="page.outlook.base_rates" label="Why start from base rates" /></div>
      <div className="card ratio-form">
        {own === "preset" && <label style={{ gridColumn: "1 / -1" }}>How often…<select value={String(q.preset)} onChange={(e) => set("preset", e.target.value)}>
          {presets.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}</select></label>}
        {own === "event" && <>
          <label>Event<select value={String(q.event)} onChange={(e) => set("event", e.target.value)}>
            {kinds.map((k) => <option key={k.kind} value={k.kind}>{k.label}</option>)}</select></label>
          <label>Chance within (years)<input type="number" min={1} max={50} value={q.within ?? 1} onChange={(e) => set("within", Number(e.target.value))} /></label>
        </>}
        {own === "rule" && <>
          <label>Indicator<input value={String(q.indicator ?? "")} onChange={(e) => set("indicator", e.target.value)} /></label>
          <label>Once it is<span className="row"><select value={String(q.if_op)} onChange={(e) => set("if_op", e.target.value)}><option>above</option><option>below</option></select>
            <input type="number" step="any" value={q.if_value ?? ""} onChange={(e) => set("if_value", e.target.value === "" ? undefined : Number(e.target.value))} style={{ width: 90 }} /></span></label>
          <label>How often is it<span className="row"><select value={String(q.then_op)} onChange={(e) => set("then_op", e.target.value)}><option>above</option><option>below</option></select>
            <input type="number" step="any" value={q.then_value ?? ""} onChange={(e) => set("then_value", e.target.value === "" ? undefined : Number(e.target.value))} style={{ width: 90 }} /></span></label>
          <label>Within (years)<input type="number" min={1} max={50} value={q.within ?? 2} onChange={(e) => set("within", Number(e.target.value))} /></label>
        </>}
        <label>Since<input type="number" min={1800} max={2030} value={q.start ?? 1960} onChange={(e) => set("start", Number(e.target.value))} /></label>
        <label>Country (optional)<CountryChoice value={String(q.entity ?? "")} onChange={(c) => set("entity", c)} /></label>
        {q.entity && <div><button onClick={() => set("entity", undefined)}>All countries</button></div>}
      </div>
      {error && <p className="error">{error}</p>}
      {r && <BaseResult r={r} />}
    </>
  );
}

function BaseResult({ r }: { r: BaseRate }) {
  return (
    <div className="card">
      <div className="card-head"><h3>{r.title || (r.kind === "event" ? `${r.event} per country-year` : `${r.indicator}: ${r.if_op} ${r.if_value}, then ${r.then_op} ${r.then_value}`)}</h3>
        <AskButton title={`Base rate: ${r.title}`} parts={() => [{ key: "data", kind: "data", label: "Base rate", text: JSON.stringify({ ...r, examples: r.examples?.slice(0, 10) }) }]} /></div>
      {r.kind === "event" ? (
        <>
          <p className="big-number">{pct(r.rate, 2)} <span className="small muted">of country-years since {r.start}: {r.cases} cases in {r.country_years?.toLocaleString()} country-years
            ({r.countries} countries)</span></p>
          {(r.within ?? 1) > 1 && <p>About <b>{pct(r.chance_within, 1)}</b> within {r.within} years, if each year were like the average one.</p>}
          {r.by_decade && r.by_decade.length > 0 && <p className="small">By decade: {r.by_decade.map((d) => `${d.decade}s ${pct(d.rate, 2)}`).join(", ")}</p>}
          {r.top && r.top.length > 0 && <p className="small">Most often: {r.top.slice(0, 8).map((t) => `${t.entity_id} ${t.cases}`).join(", ")}</p>}
        </>
      ) : (
        <p className="big-number">{r.rate == null ? "No cases" : pct(r.rate)} <span className="small muted">{r.happened} of {r.cases} times since {r.start}
          (a spell counts from the first year it met the condition; spells too recent to have had {r.within} years are left out)</span></p>
      )}
      {r.examples && r.examples.length > 0 && (
        <details><summary className="small">Examples</summary>
          <ul className="small">{r.examples.map((e, i) => <li key={i}>{e.year} {e.entity_id}: {e.title ?? `${Number(e.value?.toFixed(2))}${e.then_year ? `, then ${Number(e.then_value?.toFixed(2))} in ${e.then_year}` : ", did not follow"}`}</li>)}</ul></details>
      )}
      <p className="caption">Counted from the events and figures the app holds; events depend on each source&apos;s coverage, so treat rare kinds as rough.</p>
    </div>
  );
}

// ----------------------------------------------------------------------------- watchlist
function WatchTab() {
  const s = useSettings();
  const [items, setItems] = useState<Watch[] | null>(null);
  const [w, setW] = useState<Partial<Watch>>({ kind: "indicator", op: "above" });
  const [error, setError] = useState<string | null>(null);
  const load = () => pred.watchlist().then((x) => setItems(x.items)).catch(() => setItems([]));
  useEffect(() => { load(); }, []);
  const add = (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    pred.addWatch(w).then(() => { load(); setW({ kind: w.kind, op: "above" }); }).catch((err) => setError(String(err.message || err)));
  };
  return (
    <>
      {!s.watchlist_on && <p className="muted">Watchlist alerts are off in Settings &gt; Predictions: the list still works here but nothing shows on the Briefing.</p>}
      <form className="card ratio-form" onSubmit={add}>
        <label>Watch<select value={w.kind} onChange={(e) => setW({ kind: e.target.value as Watch["kind"], op: "above" })}>
          <option value="indicator">An indicator crossing a line</option><option value="crowd">A crowd question moving</option>
          <option value="forecast">An IMF forecast being revised</option>
          <option value="place">A place: fighting, earthquakes, events, CrisisWatch, Stress now, warning signs</option></select></label>
        {w.kind === "place" && <>
          <label>Country<CountryChoice value={w.entity ?? ""} onChange={(c) => setW({ ...w, entity: c })} /></label>
          <fieldset><legend className="small">Tell me about</legend>
            {PLACE_CHECKS.map(([k, l]) => {
              const on = (w.checks ?? PLACE_CHECKS.map(([c]) => c)).some((c) => c === k);
              return <label key={k} className="small"><input type="checkbox" checked={on} onChange={(e) => {
                const cur = (w.checks ?? PLACE_CHECKS.map(([c]) => c)).filter((c): c is string => typeof c === "string");
                setW({ ...w, checks: e.target.checked ? [...cur, k] : cur.filter((c) => c !== k) });
              }} /> {l}</label>;
            })}
          </fieldset>
          <p className="caption">For a circle round a spot (say 300 km round a port), right-click the map: Watch around here.</p>
        </>}
        {w.kind !== "crowd" && w.kind !== "place" && <>
          <label>Indicator<input required value={w.indicator ?? ""} onChange={(e) => setW({ ...w, indicator: e.target.value })} placeholder="inflation" /></label>
          <label>Country<CountryChoice value={w.entity ?? ""} onChange={(c) => setW({ ...w, entity: c })} /></label>
        </>}
        {w.kind === "indicator" && <label>Alert when it<span className="row">
          <select value={w.op} style={{ width: 210 }} onChange={(e) => setW({ ...w, op: e.target.value as Watch["op"], threshold: null })}>
            {FIGURE_OPS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
          {(w.op === "above" || w.op === "below" || w.op === "move") && <input type="number" step="any" required={w.op !== "move"} value={w.threshold ?? ""}
            placeholder={w.op === "move" ? "5" : ""} onChange={(e) => setW({ ...w, threshold: e.target.value === "" ? null : Number(e.target.value) })} style={{ width: 90 }} />}</span></label>}
        {w.kind === "forecast" && <label>Revised by at least<input type="number" step="any" value={w.threshold ?? 0.5} onChange={(e) => setW({ ...w, threshold: Number(e.target.value) })} /></label>}
        {w.kind === "crowd" && <>
          <label>Question (site:id)<input required value={w.question_key ?? ""} onChange={(e) => setW({ ...w, question_key: e.target.value })} placeholder="metaculus:12345" /></label>
          <label>Points in a week<input type="number" min={1} max={100} value={w.points ?? ""} placeholder={String(s.crowd_move_points)} onChange={(e) => setW({ ...w, points: e.target.value ? Number(e.target.value) : null })} /></label>
        </>}
        <label>Note<input value={w.note ?? ""} onChange={(e) => setW({ ...w, note: e.target.value })} /></label>
        <div className="row"><button type="submit">Add to the watchlist</button>{error && <span className="error small">{error}</span>}</div>
      </form>
      {!items ? <p className="muted">Loading…</p> : !items.length ? <p className="muted">Nothing watched yet. A crowd question&apos;s page also has <b>Watch</b>.</p> : (
        <div className="card">
          <table className="summary-table">
            <thead><tr><th>Watching</th><th>Now</th><th /></tr></thead>
            <tbody>{items.map((x) => (
              <tr key={x.id}><td>{x.alert && <b className="error">Alert </b>}
                {x.kind === "crowd" ? <Link href={`/crowd/question?key=${x.question_key}`}>{x.title ?? x.question_key}</Link>
                  : x.kind === "place" ? (x.lat != null && x.lon != null
                    ? <Link href={`/?at=${x.lon},${x.lat},6`}>{x.title ?? x.name ?? `${x.km} km round ${x.lat.toFixed(2)}, ${x.lon.toFixed(2)}`}</Link>
                    : <Link href={`/entity/${x.entity}`}>{x.title ?? x.name ?? x.entity}</Link>)
                  : <Link href={`/indicator/${x.indicator}?entity=${x.entity}`}>{x.indicator} in {x.entity}</Link>}
                <span className="small muted"> {x.kind === "indicator" ? (FIGURE_OPS.find(([k]) => k === x.op)?.[1] ?? x.op) + (x.threshold != null ? ` ${x.threshold}` : "")
                  : x.kind === "place" ? (x.checks ?? []).map((c) => (typeof c === "string" ? c : c.check)).join(", ") : x.kind === "forecast" ? `IMF revision of ${x.threshold} or more` : ""}</span>
                {x.note && <div className="small muted">{x.note}</div>}</td>
                <td className="small">{x.text}</td>
                <td><button className="link small" onClick={() => pred.removeWatch(x.id).then(load)}>Remove</button></td></tr>))}</tbody>
          </table>
          <p className="caption">Checked against the newest figures each time this page or the Briefing opens. Crowd moves use the chances saved at each refresh.</p>
        </div>
      )}
    </>
  );
}

export default function Page() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><PredictionsView /></Suspense>;
}
