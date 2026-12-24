"use client";

// Forecasts > AI forecaster: how it works, its calls with each try's forecaster and critic rounds, and the
// past-question test (questions created after the model's training cut-off, scored against the crowd).
import { useEffect, useState } from "react";
import { answerWords, JobSteps, Tries, useJob } from "@/components/calls/AiForecast";
import ScoreHelp from "@/components/calls/ScoreHelp";
import Grid from "@/components/Grid";
import { api, type AIStatus } from "@/lib/api";
import { aiForecast, type AiItem, type Pastcast } from "@/lib/calls";
import { dayText } from "@/lib/format";

function resultOf(it: AiItem): "right" | "wrong" | null {
  if (!it.outcome) return null;
  const a = it.outcome.actual;
  if (it.kind === "chance") return (it.final.chance ?? 0.5) >= 0.5 === Boolean(a) ? "right" : "wrong";
  return typeof a === "number" && it.final.low !== undefined && it.final.high !== undefined && it.final.low <= a && a <= it.final.high ? "right" : "wrong";
}

export default function AiTab() {
  const [items, setItems] = useState<AiItem[] | null>(null);
  const [runs, setRuns] = useState<Pastcast[]>([]);
  const [status, setStatus] = useState<AIStatus | null>(null);
  const [model, setModel] = useState("");
  const [cutoff, setCutoff] = useState("2025-01");
  const [n, setN] = useState(20);
  const [jobId, setJobId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const job = useJob(jobId);
  const load = () => {
    aiForecast.list().then((x) => setItems(x.items)).catch((e) => setError(String(e)));
    aiForecast.pastcasts().then((x) => setRuns(x.runs)).catch(() => setRuns([]));
  };
  useEffect(() => {
    load();
    api.aiStatus().then((s) => { setStatus(s); setModel(s.default_model ?? ""); }).catch(() => setStatus(null));
    aiForecast.state().then((s) => { if (s.running?.kind === "pastcast") setJobId(s.running.id); }).catch(() => undefined);
  }, []);
  useEffect(() => { if (job && job.state !== "running") load(); }, [job?.state]); // eslint-disable-line react-hooks/exhaustive-deps
  const start = () => {
    setError(null);
    aiForecast.pastcast({ cutoff, n, model: model || undefined }).then((j) => setJobId(j.id)).catch((e) => setError(String(e)));
  };
  const scored = (items ?? []).filter((i) => resultOf(i));
  const right = scored.filter((i) => resultOf(i) === "right").length;
  return (
    <Grid>
      <div className="card">
        <h3>How the AI forecaster works</h3>
        <p className="small">A model on this computer (through Ollama) answers the app&apos;s questions in its own way, copying what worked
          for the best bots in forecasting contests. It never sees the app&apos;s or the crowd&apos;s answer (unless Settings say so), so it is a
          separate voice that can join a <b>Team call</b> once its record is good enough.</p>
        <ol className="small">
          <li><b>Evidence:</b> the base rate, the figures behind the question, similar questions that already closed and how they came out,
            recent news on the country, and one web search (Brave, at most the number a day set in Settings).</li>
          <li><b>Forecaster:</b> starts from the base rate, then adjusts step by step for what is different this time.</li>
          <li><b>Critic:</b> a fresh reviewer checks for misread questions, wrong dates, ignored base rates and overconfidence. The
            forecaster revises until the critic agrees (up to 4 rounds).</li>
          <li><b>Several tries:</b> the whole thing runs 3 times and the middle answer is kept, which steadies a model that answers differently each time.</li>
        </ol>
        <p className="small muted">Start it from any open question on <b>Coming up</b> or <b>Where they disagree</b> ("Ask the AI to forecast this").
          Its calls sit in your log as <b>AI (local)</b> and are scored the same way as every other forecaster, so its grade on Track record
          is earned, not assumed.</p>
      </div>

      <div className="card">
        <div className="card-head"><h3>Its calls</h3><span className="spacer" />
          {scored.length > 0 && <span className="small">{right} of {scored.length} settled were right</span>}</div>
        {error && <p className="error">{error}</p>}
        {items === null ? <p className="muted">Loading…</p> : !items.length ? <p className="muted">No AI forecasts yet.</p> : (
          <div className="ai-list">
            {items.map((it) => {
              const r = resultOf(it);
              return (
                <details key={it.id} className="ai-item">
                  <summary><b>{answerWords(it.final, it.kind)}</b> {it.question}
                    <span className="muted small"> · {it.model} · {dayText(it.at)}{it.due ? ` · due ${dayText(it.due)}` : ""}</span>
                    {r && <span className={`grade-chip ${r === "right" ? "proven" : "weak"}`}>{r === "right" ? "Right" : "Wrong"}</span>}
                    {it.deleted && <span className="muted small"> (removed from the log)</span>}</summary>
                  <Tries tries={it.tries} kind={it.kind} />
                  <details className="small"><summary>Evidence it read</summary>
                    {it.evidence.map((e, i) => <div key={i}><b>{e.label}</b><pre className="ai-evidence">{e.text}</pre></div>)}</details>
                </details>
              );
            })}
          </div>
        )}
      </div>

      <div className="card">
        <h3>Test it on past questions</h3>
        <p className="small">A fair test needs questions the model cannot already know the answer to. Give the month its training
          ended (the model&apos;s card on ollama.com usually says) and it is asked yes/no crowd questions created after that which have
          since closed, two weeks before each closed, with no web or news. Its answers are scored against the crowd&apos;s chance at that
          same moment. Lower Brier is better: always saying 50% scores 0.250.</p>
        {!(job?.state === "running") && (
          <div className="row" style={{ gap: 12, flexWrap: "wrap", alignItems: "center" }}>
            <label className="small">Model <select value={model} onChange={(e) => setModel(e.target.value)}>
              {(status?.models ?? []).map((m) => <option key={m.name} value={m.name}>{m.name}</option>)}</select></label>
            <label className="small">Training ended <input type="month" value={cutoff} onChange={(e) => setCutoff(e.target.value)} /></label>
            <label className="small">Questions <select value={n} onChange={(e) => setN(Number(e.target.value))}>
              {[10, 20, 50, 100].map((x) => <option key={x} value={x}>{x}</option>)}</select></label>
            <button className="primary" onClick={start} disabled={!status?.ollama.ok}>Start the test</button>
            <span className="small muted">One try per question; about a minute each on a large model.</span>
          </div>
        )}
        {job && <>{job.state === "running" && <button className="link small" onClick={() => aiForecast.stop(job.id)}>Stop after this question</button>}<JobSteps job={job} /></>}
        {runs.map((r) => (
          <details key={r.id} className="ai-item" open={r === runs[0]}>
            <summary><b>{r.model}</b>, training ended {r.cutoff.slice(0, 7)}: {r.n} questions
              {typeof r.brier_ai === "number" && <> · Brier {r.brier_ai.toFixed(3)}</>}
              {typeof r.brier_crowd === "number" && <> vs crowd {r.brier_crowd.toFixed(3)}</>}
              <span className="muted small"> · {dayText(r.at)}</span></summary>
            <p className="small">{r.words}</p>
            <table className="small ai-past">
              <thead><tr><th>Question</th><th>Asked</th><th>AI</th><th>Crowd</th><th>Came</th></tr></thead>
              <tbody>{r.rows.map((x) => (
                <tr key={x.key}><td>{x.title}</td><td>{x.asked}</td><td>{Math.round(100 * x.ai)}%</td>
                  <td>{x.crowd === null ? "–" : `${Math.round(100 * x.crowd)}%`}</td><td>{x.yes ? "Yes" : "No"}</td></tr>))}</tbody>
            </table>
          </details>
        ))}
      </div>
      <ScoreHelp only={["Brier score (chances)", "Calibration", "Grades", "Team call"]} />
    </Grid>
  );
}
