"use client";

// One prediction, the same card everywhere (Coming up, the Briefing, the country page): the question,
// the call against the usual, its likely range, when it is due, a grade from its record and who made it.
// Solid edge: the app's own models. Dashed: the crowd, experts or you.
import Link from "next/link";
import Flag from "@/components/Flag";
import { actualWords, type Call, callWords, dueWords, type Grade, gradeMeaning, movedWords, num, questionUnder, rangeWords, usualWords } from "@/lib/calls";

export function GradeChip({ g, c }: { g: Grade; c?: Pick<Call, "kind" | "usual_label" | "src"> }) {
  return <span className={`grade-chip ${g.key}`} title={gradeMeaning(g, c)}>{g.label}</span>;
}

/** A team call's voices: each one's figure and its weight in the team, or why it was left out. */
export function TeamMembers({ c }: { c: Call }) {
  if (!c.members?.length) return null;
  const v = (x: number) => (c.kind === "chance" ? `${Math.round(100 * x)}%` : num(x, c.unit, c.decimals));
  return (
    <div className="team-members">
      {c.members.map((m) => (
        <div key={m.group} className={`team-member${m.weight ? "" : " out"}`}
          title={m.weight ? `Weight ${Math.round(100 * m.weight)}% from its record: ${m.checked} checked${m.skill !== null ? `, ${Math.round(100 * m.skill)}% better than the simple guess` : ""}`
            : `Left out: ${m.left_out}`}>
          <span className="tm-who">{m.who}</span>
          <span className="tm-bar"><i style={{ width: `${Math.round(100 * m.weight)}%` }} /></span>
          <span className="tm-v">{v(m.value)}</span>
        </div>
      ))}
      <div className="caption">{c.plain_average ? "Plain average: no voice has a proven record yet."
        : "Bar: weight from each voice's own record. Grey: left out (hover to see why)."}
        {(c.disagree ?? 0) >= 1 ? ` The voices disagree a lot (${c.disagree!.toFixed(1)} times the app's own range).` : ""}</div>
    </div>
  );
}

export function LastFive({ g }: { g: Grade }) {
  if (!g.last5.length) return null;
  return (
    <span className="last5" title={`Its last ${g.last5.length} scored: ${g.last5.join(", ")}`} aria-label={`Last ${g.last5.length} results`}>
      {g.last5.map((r, i) => <i key={i} className={r}>{r === "right" ? "✓" : "✗"}</i>)}
    </span>
  );
}

/** The call (blue tick), the usual (grey tick), the likely range (band) and, once in, what came (dark dot). */
export function RangeBar({ c }: { c: Call }) {
  if (c.kind === "date") return null;
  const chance = c.kind === "chance";
  const v = Number(c.value);
  const actual = typeof c.actual === "number" ? c.actual : typeof c.actual === "boolean" ? (c.actual ? 1 : 0) : null;
  const xs = chance ? [0, 1] : [v, c.lo, c.hi, c.usual, actual].filter((x): x is number => typeof x === "number" && Number.isFinite(x));
  if (!chance && (xs.length < 2 || c.lo === null)) return null;
  let lo = Math.min(...xs), hi = Math.max(...xs);
  if (!chance) { const pad = (hi - lo) * 0.15 || Math.abs(hi) * 0.05 || 1; lo -= pad; hi += pad; }
  const at = (x: number) => `${Math.max(0, Math.min(100, (100 * (x - lo)) / (hi - lo)))}%`;
  return (
    <div className="call-range" aria-hidden>
      {!chance && c.lo !== null && c.hi !== null && <i className="band" style={{ left: at(c.lo), width: `calc(${at(c.hi)} - ${at(c.lo)})` }} />}
      {chance && <i className="band" style={{ left: 0, width: at(v) }} />}
      {c.usual !== null && <s style={{ left: at(c.usual) }} />}
      <u style={{ left: at(v) }} />
      {actual !== null && !chance && <b style={{ left: at(actual) }} />}
    </div>
  );
}

/** The later weeks (or years) of the same series as a small line: the call, then each one after it. */
export function AheadPath({ c }: { c: Call }) {
  const pts = [Number(c.value), ...(c.ahead ?? []).map((a) => a.value)].filter((v) => Number.isFinite(v));
  if (pts.length < 2) return null;
  const lo = Math.min(...pts), hi = Math.max(...pts), span = hi - lo || 1;
  const d = pts.map((v, i) => `${i ? "L" : "M"}${(100 * i) / (pts.length - 1)},${18 - (16 * (v - lo)) / span + 1}`).join(" ");
  return (
    <svg className="call-ahead" viewBox="0 0 100 20" preserveAspectRatio="none" aria-hidden>
      <path d={d} fill="none" stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

export default function CallCard({ c, names = {}, compact = false, showOutcome = false, showTopic, under, onAsk }: {
  c: Call; names?: Record<string, string>; compact?: boolean; showOutcome?: boolean; showTopic?: string;
  /** The country named in the heading above the card, left out of the question. */
  under?: string;
  /** Offer "Ask the AI to forecast this" under open questions the AI can answer. */
  onAsk?: (c: Call) => void;
}) {
  const usual = movedWords(c) ?? usualWords(c);
  const later = c.ahead?.length ?? 0;
  const range = rangeWords(c);
  const inner = (
    <>
      {(showTopic || c.elsewhere) && (
        <div className="call-foot"><b className="call-topic">{showTopic}</b>{c.elsewhere && <span>Outside your key countries</span>}</div>
      )}
      <div className="call-q">{!under && c.entity && c.entity !== "world" && <Flag id={c.entity} />} {under ? questionUnder(c, under) : c.question}</div>
      <div className="call-v"><span className="call-big">{callWords(c)}</span>{usual && <span className="muted small">{usual}</span>}</div>
      {!compact && <RangeBar c={c} />}
      {!compact && later > 0 && (
        <div className="call-foot" title={(c.ahead ?? []).map((a) => `${a.target}: ${num(a.value, c.unit, c.decimals)}`).join("\n")}>
          <span>+{later} more {c.family === "stat" ? (later === 1 ? "year" : "years") : later === 1 ? "week" : "weeks"} ahead</span>
          <AheadPath c={c} />
        </div>
      )}
      {!compact && !!c.folded && <div className="call-foot"><span>Likeliest of {c.folded + 1} related questions on {c.who}</span></div>}
      {!compact && <TeamMembers c={c} />}
      <div className="call-foot"><span>{range ?? (c.kind === "chance" ? "Chance of yes" : "")}</span><span>{dueWords(c.due)}</span></div>
      {!compact && typeof c.raw === "number" && (
        <div className="call-foot muted" title="Chances are kept between 2% and 98%, and corrected where the model's own back-test showed it runs too sure or not sure enough.">
          <span>Model said {Math.round(1000 * c.raw) / 10}%, kept at {Math.round(100 * Number(c.value))}% (corrected from its record)</span></div>
      )}
      {showOutcome && c.state !== "open" && (
        <div className="call-foot"><span>Came: <b>{actualWords(c)}</b></span>
          {c.result && <span className={`grade-chip ${c.result === "right" ? "proven" : "weak"}`}>{c.result === "right" ? "Right" : "Wrong"}</span>}</div>
      )}
      <div className="call-foot"><span className="chips-row"><GradeChip g={c.grade} c={c} /><LastFive g={c.grade} /></span>
        <span className="muted" title={c.why.join("\n")}>{c.who}</span></div>
    </>
  );
  const cls = `call-card${c.src === "team" ? " team" : c.who_kind !== "app" ? " other" : ""}${c.grade.key === "weak" ? " weak" : ""}${compact ? " compact" : ""}`;
  const title = [c.unit && c.kind === "number" ? `In ${c.unit}` : "", c.why.length ? `Why: ${c.why.join(" · ")}` : ""].filter(Boolean).join("\n") || undefined;
  const card = c.href.startsWith("http")
    ? <a className={cls} href={c.href} target="_blank" rel="noreferrer" title={title}>{inner}</a>
    : <Link className={cls} href={c.href} title={title}>{inner}</Link>;
  if (!onAsk || c.src === "log" || c.kind === "date" || c.state !== "open") return card;
  return (
    <div className="call-cell">{card}
      <button className="link small ai-ask" onClick={() => onAsk(c)} title="A local model makes its own forecast on this question, checked by a critic">Ask the AI to forecast this</button>
    </div>
  );
}

