"use client";

// The AI forecaster: ask a local model (Ollama) to make its own forecast on one of the app's questions, and watch
// it work: evidence gathered, then in each try a forecaster and a critic that checks it, revising until they agree.
// The middle of the tries goes into your predictions log as "AI (local)", scored like every other forecaster.
import { useEffect, useRef, useState } from "react";
import { api, type AIStatus } from "@/lib/api";
import { type AiAnswer, aiForecast, type AiJob, type AiState, type AiTry, type Call, num } from "@/lib/calls";

export function answerWords(a: AiAnswer | null | undefined, kind: "chance" | "number", unit?: string | null): string {
  if (!a) return "no answer";
  if (kind === "chance") return a.chance === undefined ? "no answer" : `${Math.round(100 * a.chance)}%`;
  return a.value === undefined ? "no answer" : `${num(a.value, unit)} (80% range ${num(a.low ?? null, unit)} to ${num(a.high ?? null, unit)})`;
}

/** Each try as a short dialogue: forecaster, critic's problems, revised forecast. */
export function Tries({ tries, kind, unit }: { tries: AiTry[]; kind: "chance" | "number"; unit?: string | null }) {
  return (
    <div className="ai-tries">
      {tries.map((t, i) => (
        <details key={i} className="ai-try">
          <summary>Try {i + 1}: <b>{answerWords(t.answer, kind, unit)}</b>
            <span className="muted small"> · {t.steps.filter((s) => s.who === "critic").length} critic round{t.steps.filter((s) => s.who === "critic").length === 1 ? "" : "s"}</span></summary>
          {t.steps.map((s, j) => s.who === "forecaster" ? (
            <div key={j} className="ai-step forecaster"><b>Forecaster: {answerWords(s.said, kind, unit)}</b>
              {s.base_rate && <p className="small"><i>Base rate:</i> {s.base_rate}</p>}
              {s.reasoning && <p className="small">{s.reasoning}</p>}</div>
          ) : (
            <div key={j} className={`ai-step critic${s.agree ? " agree" : ""}`}><b>Critic: {s.agree ? "agrees" : "asks for changes"}</b>
              {!!s.problems?.length && <ul className="small">{s.problems.map((p, k) => <li key={k}>{p}</li>)}</ul>}</div>
          ))}
        </details>
      ))}
    </div>
  );
}

/** Poll a background job until it ends. */
export function useJob(id: string | null): AiJob | null {
  const [job, setJob] = useState<AiJob | null>(null);
  useEffect(() => {
    if (!id) { setJob(null); return; }
    let live = true;
    let t: ReturnType<typeof setTimeout>;
    const tick = () => aiForecast.job(id).then((j) => {
      if (!live) return;
      setJob(j);
      if (j.state === "running") t = setTimeout(tick, 1500);
    }).catch(() => { if (live) t = setTimeout(tick, 4000); });
    tick();
    return () => { live = false; clearTimeout(t); };
  }, [id]);
  return job;
}

export function JobSteps({ job }: { job: AiJob }) {
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [job.steps.length]);
  return (
    <div className="ai-steps">
      {job.steps.map((s, i) => <div key={i}><span className="muted">{s.at}</span> {s.text}</div>)}
      {job.state === "running" && <div className="muted">Working… (a local model can take a minute or more per step)</div>}
      {job.error && <div className="error">{job.error}</div>}
      <div ref={end} />
    </div>
  );
}

/** The panel: pick a model, web search on or off, how many tries; start; watch; result. */
export default function AiForecastPanel({ c, onClose }: { c: Call; onClose: () => void }) {
  const [status, setStatus] = useState<AIStatus | null>(null);
  const [st, setSt] = useState<AiState | null>(null);
  const [model, setModel] = useState("");
  const [web, setWeb] = useState(true);
  const [runs, setRuns] = useState(3);
  const [jobId, setJobId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const job = useJob(jobId);
  useEffect(() => {
    api.aiStatus().then((s) => { setStatus(s); setModel(s.default_model ?? ""); }).catch((e) => setError(String(e)));
    aiForecast.state().then((s) => {
      setSt(s); setWeb(Boolean(s.settings.ai_forecast_web) && s.search.ready); setRuns(Number(s.settings.ai_forecast_runs) || 3);
      if (s.running && s.running.title === c.question) setJobId(s.running.id);
    }).catch(() => setSt(null));
  }, [c.question]);
  const kind = c.kind === "chance" ? "chance" : "number";
  const start = () => {
    setError(null);
    aiForecast.start({ call_id: c.id, model: model || undefined, runs, web }).then((j) => setJobId(j.id)).catch((e) => setError(String(e)));
  };
  const res = job?.state === "done" ? job.result : null;
  return (
    <div className="modal-back" onClick={onClose}>
      <div className="modal card ai-panel" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="AI forecaster">
        <div className="card-head"><h3>Ask the AI to forecast</h3><span className="spacer" /><button className="link" onClick={onClose}>Close</button></div>
        <p className="call-q">{c.question}</p>
        <p className="small muted">The model works like the stronger forecasting bots: it starts from the base rate, reads the figures,
          similar questions that already closed, recent news{web ? " and one web search" : ""}, then a critic checks each forecast and it
          revises until they agree. It does this {runs} separate time{runs === 1 ? "" : "s"} and keeps the middle answer. It does not see
          the app&apos;s or the crowd&apos;s answer{st?.settings.ai_forecast_sees_others ? " (Settings say it may)" : ""}, so it stays an
          independent voice. The result goes into your log as <b>AI (local)</b> and is scored when the question settles.</p>
        {!job && (
          <div className="row" style={{ gap: 12, flexWrap: "wrap", alignItems: "center" }}>
            <label className="small">Model <select value={model} onChange={(e) => setModel(e.target.value)}>
              {(status?.models ?? []).map((m) => <option key={m.name} value={m.name}>{m.name}{m.parameters ? ` (${m.parameters})` : ""}</option>)}
            </select></label>
            <label className="small">Tries <select value={runs} onChange={(e) => setRuns(Number(e.target.value))}>
              {[1, 3, 5].map((n) => <option key={n} value={n}>{n}</option>)}</select></label>
            <label className="small" title={st?.search.why || ""}><input type="checkbox" checked={web} disabled={!st?.search.ready}
              onChange={(e) => setWeb(e.target.checked)} /> Search the web{st?.search.left_today !== null && st?.search.left_today !== undefined
                ? ` (${st.search.left_today} of ${st.search.daily} left today)` : ""}</label>
            <button className="primary" onClick={start} disabled={!status?.ollama.ok}>Start</button>
            {status && !status.ollama.ok && <span className="error small">Ollama is not reachable: {status.ollama.error}</span>}
            {status?.gpu?.paused && <span className="warn-text small">{status.gpu.words} A forecast started now stops at once.</span>}
          </div>
        )}
        {error && <p className="error">{error}</p>}
        {job && <JobSteps job={job} />}
        {res && res.final && (
          <div className="ai-result">
            <p>The AI says <b className="call-big">{answerWords(res.final, kind, c.unit)}</b>
              {kind === "chance" && typeof res.final.spread === "number" && <span className="muted small"> · its tries were {Math.round(100 * res.final.spread)} points apart</span>}
            </p>
            <p className="small muted">Saved to Forecasts &gt; Your log as AI (local), using {res.model}. Evidence used:
              {res.used.figures ? ` ${res.used.figures} figures,` : ""}{res.used.similar ? ` ${res.used.similar} similar closed questions,` : ""}
              {res.used.news ? ` ${res.used.news} news items,` : ""}{res.used.web ? ` web search "${res.used.web.query}"` : " no web search"}.</p>
            <Tries tries={res.tries} kind={kind} unit={c.unit} />
          </div>
        )}
      </div>
    </div>
  );
}
